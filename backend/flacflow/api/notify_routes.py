"""New purchases (DESIGN 13.6) and notification targets."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from ..core import notifications as nt
from ..core.export import profiles as prof
from ..core.jobslot import JOB_SLOT
from ..core.notifications import Notifier
from ..core.purchase_review import ReviewStopped
from ..core.purchases import PurchaseWatcher
from ..db.models import NotificationTarget
from ..i18n import Msg, detail, fail  # noqa: F401
from .deps import get_session

router = APIRouter(prefix="/api")


def watcher_dep(request: Request) -> PurchaseWatcher:
    return request.app.state.purchases


def notifier_dep(request: Request) -> Notifier:
    return request.app.state.notifier


# ------------------------------------------------------------------ purchases


@router.get("/purchases")
def get_purchases(
    session: Session = Depends(get_session), watcher: PurchaseWatcher = Depends(watcher_dep)
) -> dict[str, Any]:
    return watcher.view(session)


@router.get("/purchases/diagnosis")
def purchase_diagnosis(
    path: str, session: Session = Depends(get_session), watcher: PurchaseWatcher = Depends(watcher_dep),
) -> dict[str, Any] | None:
    return watcher.diagnosis(session, path)


@router.get("/purchases/check")
async def check_status(request: Request) -> dict[str, int | str] | None:
    return watcher_dep(request).check_progress()


@router.post("/purchases/check")
def check_purchases(
    session: Session = Depends(get_session), watcher: PurchaseWatcher = Depends(watcher_dep)
) -> dict[str, Any]:
    """Look at the source now (also when the periodic check is off)."""
    with watcher.checking() as task:
        res = watcher.scan(force=True, task=task)
        return {**watcher.view(session), "found": len(res.found)}


class IgnoreRequest(BaseModel):
    paths: list[str] | None = None  # None = every new item


@router.post("/purchases/ignore")
def ignore_purchases(
    body: IgnoreRequest,
    session: Session = Depends(get_session),
    watcher: PurchaseWatcher = Depends(watcher_dep),
) -> dict[str, Any]:
    with JOB_SLOT:
        watcher.ignore(session, body.paths)
    return watcher.view(session)


class QueueRequest(BaseModel):
    paths: list[str]
    action: Literal["add", "remove"]


@router.post("/purchases/queue")
def edit_purchase_queue(
    body: QueueRequest,
    session: Session = Depends(get_session),
    watcher: PurchaseWatcher = Depends(watcher_dep),
) -> dict[str, Any]:
    with JOB_SLOT:
        watcher.edit_queue(session, body.paths, body.action == "add")
        return watcher.view(session)


@router.get("/purchases/review/{key}")
async def review_progress(key: str, request: Request) -> dict[str, int | str] | None:
    return watcher_dep(request).reviews.status(key)


@router.post("/purchases/review/{key}/stop")
async def stop_review(key: str, request: Request) -> dict[str, bool]:
    return {"cancelled": watcher_dep(request).reviews.cancel(key)}


@router.post("/purchases/review")
def review_purchases(
    request: Request,
    session: Session = Depends(get_session), watcher: PurchaseWatcher = Depends(watcher_dep),
) -> dict[str, Any]:
    # Reviewing existing arrivals must not announce new items or start automation.
    try:
        with watcher.reviews.track(request.headers.get("X-Preview-Id", "")) as task:
            issues: dict[str, dict[str, list[str]]] = {}
            return {**watcher.view(session), "matches": watcher.review(session, task, issues=issues), "issues": issues}
    except ReviewStopped as exc:
        raise fail(409, "purchases.stopped") from exc


class InboxRequest(BaseModel):
    undoable: bool = False
    paths: list[str]
    signatures: dict[str, str] | None = None
    matched: set[str] | None = None
    state: Literal["processed", "ignored", "deferred", "attention", "inbox"]


@router.post("/purchases/state")
def purchase_state(
    request: Request,
    body: InboxRequest,
    session: Session = Depends(get_session),
    watcher: PurchaseWatcher = Depends(watcher_dep),
) -> dict[str, Any]:
    paths = list(dict.fromkeys(body.paths))
    key = request.headers.get("X-Preview-Id", "") if body.state == "processed" else ""
    try:
        with watcher.reviews.track(key) as task:
            if body.state == "processed" and body.matched:
                # Read only selected outputs outside the process-wide job startup lock.
                matches = watcher.review(session, task, body.matched.intersection(paths))
                paths = [p for p in paths if p not in body.matched or matches.get(p) == "full"]
                session.expire_all()
            digests = (watcher.confirmation_digests(paths, body.signatures or {}, task)
                       if body.state == "processed" else {})
            with JOB_SLOT:
                count, token = watcher.change_state(
                    session, paths, body.state, undoable=body.undoable, signatures=body.signatures,
                    matched=body.matched, review=task if key else None, digests=digests,
                )
    except ReviewStopped as exc:
        raise fail(409, "purchases.stopped") from exc
    result = watcher.view(session)
    if body.undoable:
        result.update(updated=count, undo_token=token)
    return result


class UndoInboxRequest(BaseModel):
    token: str


@router.post("/purchases/undo")
def undo_purchase_state(
    body: UndoInboxRequest,
    session: Session = Depends(get_session),
    watcher: PurchaseWatcher = Depends(watcher_dep),
) -> dict[str, Any]:
    with JOB_SLOT:
        if not watcher.undo_state(session, body.token):
            raise fail(409, "purchases.undo_stale")
    return watcher.view(session)


# ------------------------------------------------------------------ notification targets


class TargetIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["ntfy", "gotify", "webhook"]
    enabled: bool = True
    events: list[str] = Field(default_factory=list)
    url: str = ""
    topic: str = ""
    priority: int | None = None
    # write-only: None keeps the stored value, "" clears it
    token: str | None = None
    template: str | None = None
    headers: dict[str, str] | None = None


def _apply(t: NotificationTarget, body: TargetIn) -> None:
    cfg_in: dict[str, Any] = {"url": body.url, "topic": body.topic, "token": body.token,
                              "template": body.template, "headers": body.headers}
    if body.priority is not None:
        cfg_in["priority"] = body.priority
    try:
        cfg = nt.clean_config(body.kind, cfg_in, t.config if t.kind == body.kind else None)
        events = nt.clean_events(body.events)
    except ValueError as exc:
        raise HTTPException(400, detail(exc)) from exc
    t.name = body.name.strip()
    if not t.name:
        raise fail(400, "name.empty")
    t.kind = body.kind
    t.enabled = body.enabled
    t.config = cfg
    t.events = events


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise fail(409, "notify.exists") from exc


@router.get("/notifications")
def list_targets(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.exec(
        select(NotificationTarget).order_by(col(NotificationTarget.position), col(NotificationTarget.id))
    ).all()
    return {"targets": [nt.target_view(t) for t in rows], "events": {e: Msg(c) for e, c in nt.EVENTS.items()},
            "default_template": nt.DEFAULT_TEMPLATE, "placeholders": list(nt.PLACEHOLDERS),
            "language": nt.get_language(session)}


class LanguageIn(BaseModel):
    language: str


@router.put("/notifications/language")
def set_language(body: LanguageIn, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The language of the notification titles and bodies (DESIGN 15.3)."""
    try:
        lang = nt.validate_language(body.language)
    except ValueError as exc:
        raise HTTPException(400, detail(exc)) from exc
    prof.set_setting(session, nt.SETTING_LANGUAGE, lang)
    session.commit()
    return {"language": lang}


@router.post("/notifications", status_code=201)
def create_target(body: TargetIn, session: Session = Depends(get_session)) -> dict[str, Any]:
    t = NotificationTarget(
        name=body.name,
        position=session.exec(select(func.count()).select_from(NotificationTarget)).one(),
    )
    _apply(t, body)
    session.add(t)
    _commit(session)
    session.refresh(t)
    return nt.target_view(t)


@router.put("/notifications/{target_id}")
def update_target(
    target_id: int, body: TargetIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    t = session.get(NotificationTarget, target_id)
    if t is None:
        raise fail(404, "notify.not_found")
    _apply(t, body)
    session.add(t)
    _commit(session)
    session.refresh(t)
    return nt.target_view(t)


@router.delete("/notifications/{target_id}", status_code=204)
def delete_target(target_id: int, session: Session = Depends(get_session)) -> None:
    t = session.get(NotificationTarget, target_id)
    if t is None:
        raise fail(404, "notify.not_found")
    session.delete(t)
    session.commit()


@router.post("/notifications/{target_id}/test")
def test_target(
    target_id: int,
    session: Session = Depends(get_session),
    notifier: Notifier = Depends(notifier_dep),
) -> dict[str, Any]:
    if session.get(NotificationTarget, target_id) is None:
        raise fail(404, "notify.not_found")
    ok, message = notifier.send_test(target_id)
    session.expire_all()
    t = session.get(NotificationTarget, target_id)
    return {"ok": ok, "message": message, "target": nt.target_view(t) if t else None}

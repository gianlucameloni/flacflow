"""New purchases (DESIGN 13.6) and notification targets."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from ..core import notifications as nt
from ..core.notifications import Notifier
from ..core.purchases import PurchaseWatcher
from ..db.models import NotificationTarget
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


@router.post("/purchases/check")
def check_purchases(
    session: Session = Depends(get_session), watcher: PurchaseWatcher = Depends(watcher_dep)
) -> dict[str, Any]:
    """Look at the source now (also when the periodic check is off)."""
    res = watcher.scan(force=True)
    return {**watcher.view(session), "found": len(res.found)}


class IgnoreRequest(BaseModel):
    paths: list[str] | None = None  # None = every new item


@router.post("/purchases/ignore")
def ignore_purchases(
    body: IgnoreRequest,
    session: Session = Depends(get_session),
    watcher: PurchaseWatcher = Depends(watcher_dep),
) -> dict[str, Any]:
    watcher.ignore(session, body.paths)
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
        raise HTTPException(400, str(exc)) from exc
    t.name = body.name.strip()
    if not t.name:
        raise HTTPException(400, "Nome vuoto")
    t.kind = body.kind
    t.enabled = body.enabled
    t.config = cfg
    t.events = events


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Esiste già una notifica con questo nome") from exc


@router.get("/notifications")
def list_targets(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.exec(
        select(NotificationTarget).order_by(col(NotificationTarget.position), col(NotificationTarget.id))
    ).all()
    return {"targets": [nt.target_view(t) for t in rows], "events": nt.EVENTS,
            "default_template": nt.DEFAULT_TEMPLATE, "placeholders": list(nt.PLACEHOLDERS)}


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
        raise HTTPException(404, "Notifica non trovata")
    _apply(t, body)
    session.add(t)
    _commit(session)
    session.refresh(t)
    return nt.target_view(t)


@router.delete("/notifications/{target_id}", status_code=204)
def delete_target(target_id: int, session: Session = Depends(get_session)) -> None:
    t = session.get(NotificationTarget, target_id)
    if t is None:
        raise HTTPException(404, "Notifica non trovata")
    session.delete(t)
    session.commit()


@router.post("/notifications/{target_id}/test")
def test_target(
    target_id: int,
    session: Session = Depends(get_session),
    notifier: Notifier = Depends(notifier_dep),
) -> dict[str, Any]:
    if session.get(NotificationTarget, target_id) is None:
        raise HTTPException(404, "Notifica non trovata")
    ok, message = notifier.send_test(target_id)
    session.expire_all()
    t = session.get(NotificationTarget, target_id)
    return {"ok": ok, "message": message, "target": nt.target_view(t) if t else None}

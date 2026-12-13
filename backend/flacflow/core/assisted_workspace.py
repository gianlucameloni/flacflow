"""Persist the prepared-purchase handoff with the current workspace."""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

from ..db.models import AppSetting, Workspace

_KEY = "assisted_workspace"


def handoff(session: Session, ws: Workspace, provider: str, preparation: dict[str, Any]) -> None:
    marker = session.get(AppSetting, _KEY) or AppSetting(key=_KEY)
    marker.value = {
        "workspace_id": ws.id,
        "provider": provider,
        "profile_id": preparation["profile_id"],
        "status": preparation["status"],
        "reason": preparation["reason"],
    }
    ws.automatic = False
    session.add(marker)
    session.add(ws)
    session.commit()


def assisted_view(session: Session, ws: Workspace) -> dict[str, Any] | None:
    marker = session.get(AppSetting, _KEY)
    if marker is not None and isinstance(marker.value, dict) and marker.value.get("workspace_id") == ws.id:
        return {key: value for key, value in marker.value.items() if key != "workspace_id"}
    return None


def clear_assisted(session: Session) -> None:
    marker = session.get(AppSetting, _KEY)
    if marker is not None:
        session.delete(marker)

from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request
from sqlmodel import Session

from ..core.events import EventBus
from ..core.workspace import WorkspaceManager
from ..db.models import Workspace
from ..settings import Settings


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_manager(request: Request) -> WorkspaceManager:
    return request.app.state.manager


def get_bus(request: Request) -> EventBus:
    return request.app.state.bus


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


def require_workspace(
    session: Session = Depends(get_session), manager: WorkspaceManager = Depends(get_manager)
) -> Workspace:
    ws = manager.current(session)
    if ws is None:
        raise HTTPException(404, "Nessun workspace aperto")
    if ws.status != "loaded":
        raise HTTPException(409, f"Workspace non pronto ({ws.status})")
    return ws

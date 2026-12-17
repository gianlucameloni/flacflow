from collections.abc import Iterator

from fastapi import Depends, Request
from sqlmodel import Session

from ..core.events import EventBus
from ..core.workspace import WorkspaceManager
from ..db.models import Workspace
from ..i18n import fail
from ..settings import Settings


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_manager(request: Request) -> WorkspaceManager:
    return request.app.state.manager


def get_bus(request: Request) -> EventBus:
    return request.app.state.bus


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        expected = request.headers.get("X-FlacFlow-Workspace")
        if expected and request.method in {"POST", "PUT", "DELETE", "PATCH"}:
            current = get_manager(request).current(session)
            if not current or str(current.id) != expected:
                raise fail(409, "workspace.switch_busy")
        yield session


def require_workspace(
    session: Session = Depends(get_session), manager: WorkspaceManager = Depends(get_manager)
) -> Workspace:
    ws = manager.current(session)
    if ws is None:
        raise fail(404, "workspace.none")
    if ws.status != "loaded":
        raise fail(409, "workspace.not_ready", status=ws.status)
    return ws

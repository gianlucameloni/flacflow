"""Tag coverage of the library (DESIGN 18.17): information only."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlmodel import Session

from ..core import tag_coverage
from ..db.models import Workspace
from .deps import get_session, require_workspace

router = APIRouter(prefix="/api")


@router.get("/tag-coverage")
def tag_coverage_view(session: Session = Depends(get_session), ws: Workspace = Depends(require_workspace)) -> dict[str, Any]:
    return tag_coverage.coverage(session, ws)

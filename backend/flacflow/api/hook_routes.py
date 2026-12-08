"""Command after export (DESIGN 17.10): the scripts found in the hooks folder and their settings.

The API only lists the scripts an administrator placed there and stores per-script settings. There
is no endpoint (and no field) that accepts a command, a path or arguments."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session

from ..core import hooks
from ..i18n import Msg, detail
from ..settings import Settings
from .deps import get_session, get_settings_dep

router = APIRouter(prefix="/api")


class HooksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hooks: list[hooks.HookIn]


@router.get("/hooks")
def get_hooks(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)
) -> dict[str, Any]:
    return hooks.view(settings, session)


@router.put("/hooks")
def put_hooks(
    body: HooksIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    try:
        items = hooks.validate_list(body.hooks)
    except ValueError as exc:
        raise HTTPException(400, detail(exc)) from exc
    have = set(hooks.list_scripts(settings))
    for h in items:
        # only a script that is really in the folder can be configured; a script that disappeared
        # may stay in the list when it is not being enabled
        if h["script"] not in have and h["enabled"]:
            raise HTTPException(400, detail(Msg("hooks.script_missing", script=h["script"])))
    hooks.save(session, items)
    return hooks.view(settings, session)

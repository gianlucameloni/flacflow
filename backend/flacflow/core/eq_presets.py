"""Saved equalizer curves. The player's active curve and volume live outside this store."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StringConstraints,
    TypeAdapter,
)
from sqlmodel import Session

from ..db.models import AppSetting
from ..i18n import LocalizedValueError, Msg

SETTING = "eq_presets"
MAX_PRESETS = 100


class EqBand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["peaking", "lowshelf", "highshelf"]
    frequency: StrictFloat = Field(ge=20, le=20_000, allow_inf_nan=False)
    gain: StrictFloat = Field(ge=-18, le=18, allow_inf_nan=False)
    q: StrictFloat = Field(ge=0.1, le=18, allow_inf_nan=False)


class EqPreset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    preampDb: StrictFloat = Field(ge=-36, le=12, allow_inf_nan=False)
    bands: list[EqBand] = Field(max_length=12)


def _unique_names(presets: list[EqPreset]) -> list[EqPreset]:
    seen: set[str] = set()
    for preset in presets:
        name = preset.name.casefold()
        if name in seen:
            raise LocalizedValueError(Msg("eq_presets.duplicate", name=preset.name))
        seen.add(name)
    return presets


Presets = Annotated[list[EqPreset], Field(max_length=MAX_PRESETS), AfterValidator(_unique_names)]
parse = TypeAdapter(Presets).validate_python


class PresetState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    presets: Presets
    revision: str = Field(min_length=1, max_length=64)


class Changed(LocalizedValueError):
    pass


def get(session: Session) -> PresetState:
    row = session.get(AppSetting, SETTING)
    return PresetState(presets=[], revision="0") if row is None else PresetState.model_validate(row.value)


def begin_write(session: Session) -> None:
    """Reserve the SQLite write before reading the preset state for a save or settings import."""
    connection = session.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def stage(session: Session, current: PresetState, presets: list[EqPreset]) -> PresetState:
    """Update presets in the caller's transaction and keep the revision of an unchanged list."""
    if current.presets == presets:
        return current
    state = PresetState(presets=presets, revision=uuid4().hex)
    row = session.get(AppSetting, SETTING) or AppSetting(key=SETTING)
    row.value = state.model_dump()
    session.add(row)
    return state


def replace(session: Session, incoming: PresetState) -> PresetState:
    try:
        begin_write(session)
        current = get(session)
        if current.revision != incoming.revision:
            raise Changed(Msg("eq_presets.changed"))
        state = stage(session, current, incoming.presets)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return state


def merge(current: list[EqPreset], incoming: list[EqPreset]) -> list[EqPreset]:
    by_name = {preset.name.casefold(): preset for preset in current}
    by_name.update((preset.name.casefold(), preset) for preset in incoming)
    return list(by_name.values())


def changes(current: list[EqPreset], incoming: list[EqPreset], replace_all: bool) -> dict[str, list[str]]:
    existing = {preset.name.casefold(): preset for preset in current}
    named = {preset.name.casefold(): preset for preset in incoming}
    return {
        "added": [p.name for name, p in named.items() if name not in existing],
        "replaced": [p.name for name, p in named.items() if name in existing and p != existing[name]],
        "removed": [p.name for name, p in existing.items() if name not in named] if replace_all else [],
    }

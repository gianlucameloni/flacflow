"""Local listener identities. The caller commits each change with its related data."""

import time

from sqlmodel import Session, col, select

from ..db.models import ListeningProfile
from ..db.session import begin_write
from .versions import normalized


class DuplicateName(ValueError):
    pass


def profiles(session: Session) -> list[ListeningProfile]:
    return list(session.exec(select(ListeningProfile).order_by(
        col(ListeningProfile.is_default).desc(), col(ListeningProfile.name_key)
    )))


def require(session: Session, profile_id: int) -> ListeningProfile:
    row = session.get(ListeningProfile, profile_id, populate_existing=True)
    if row is None:
        raise KeyError(profile_id)
    return row


def save(session: Session, name: str, profile_id: int | None = None) -> ListeningProfile:
    begin_write(session)
    name = " ".join(name.split())
    key = normalized(name)
    if not key or len(name) > 80:
        raise ValueError(name)
    duplicate = session.exec(select(ListeningProfile).where(ListeningProfile.name_key == key)).first()
    if duplicate and duplicate.id != profile_id:
        raise DuplicateName(name)
    now = time.time_ns() // 1_000_000
    if profile_id is None:
        row = ListeningProfile(name=name, name_key=key, created_at=now, updated_at=now)
        session.add(row)
    else:
        row = require(session, profile_id)
        row.name, row.name_key, row.updated_at = name, key, now
    session.flush()
    return row


def make_default(session: Session, profile_id: int) -> None:
    begin_write(session)
    target = require(session, profile_id)
    if target.is_default:
        return
    current = session.exec(select(ListeningProfile).where(col(ListeningProfile.is_default).is_(True))
                           .execution_options(populate_existing=True)).one()
    now = time.time_ns() // 1_000_000
    current.is_default = False
    current.updated_at = now
    session.flush()
    target.is_default = True
    target.updated_at = now
    session.flush()


def remove(session: Session, profile_id: int) -> None:
    begin_write(session)
    row = require(session, profile_id)
    if row.is_default:
        raise ValueError("Choose another default profile first.")
    session.delete(row)
    session.flush()

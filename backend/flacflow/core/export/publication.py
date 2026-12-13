"""Publish a finished temporary file; recovery must never replace a concurrent arrival."""
import os
from contextvars import ContextVar
from pathlib import Path

recovery_write: ContextVar[bool] = ContextVar("recovery_write", default=False)


def publish(tmp: Path, dest: Path) -> None:
    if recovery_write.get():
        os.link(tmp, dest)
        tmp.unlink()
    else:
        os.replace(tmp, dest)

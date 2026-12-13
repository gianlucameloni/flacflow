"""Reconcile a fresh export plan with the original run's confirmed output hashes."""
from collections import Counter
from dataclasses import dataclass, field

from sqlmodel import Session, select

from ...db.models import ExportItem, ExportRun
from ...i18n import code_of, fail
from ..history import fingerprint
from ..paths import resolve_inside
from .planner import ExportPlan


@dataclass
class Recovery:
    confirmed: dict[tuple[str, str], tuple[int, int, str]] = field(default_factory=dict)
    missing: Counter[str] = field(default_factory=Counter)
    conflicts: list[dict[str, str]] = field(default_factory=list)


def inspect(session: Session, run: ExportRun, plan: ExportPlan) -> Recovery:
    if run.cleanup or not run.recovery_inputs or run.status == "running":
        raise fail(409, "export.recovery_unavailable")
    rows = session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
    if run.status == "done" and not any(i.status in ("error", "verify_failed", "cancelled") for i in rows):
        raise fail(409, "export.recovery_unavailable")
    if plan.error_count or plan.recovery_signature != run.recovery_inputs["signature"]:
        raise fail(409, "export.recovery_changed")
    result = Recovery()
    for row in rows:
        if code_of(row.message) == "export.cover_shared":
            continue
        path = resolve_inside(plan.bases[row.destination], row.path)
        try:
            if not path.exists():
                if code_of(row.message) != "export.no_cover":
                    result.missing[row.destination] += 1
                continue
            if row.output_sha256 and path.is_file():
                fp = fingerprint(path)
                if fp[2] == row.output_sha256:
                    result.confirmed[(row.destination, row.path)] = fp
                    continue
        except OSError:
            pass
        result.conflicts.append({"destination": row.destination, "path": row.path})
    return result

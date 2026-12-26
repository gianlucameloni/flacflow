"""Reconcile a fresh export plan with the original run's confirmed output hashes."""
from collections import Counter
from dataclasses import dataclass, field
from os.path import lexists

from sqlmodel import Session, select

from ...db.models import ExportItem, ExportRun
from ...i18n import code_of, fail
from ..history import fingerprint
from ..paths import resolve_inside
from .planner import ExportPlan

OutputKey = tuple[str, str]
FAILED = ("error", "verify_failed")
DEFERRED = {
    "export.checksum_not_written", "export.lrc_not_written", "export.manifest_not_written",
    "export.playlist_not_written",
}


@dataclass
class Recovery:
    # Unaffected files are outside a failed-only retry. Keep the expected digest
    # for Cleanup without treating the file as verified or opening it during retry.
    previously_verified: set[OutputKey] = field(default_factory=set)
    previously_written: set[OutputKey] = field(default_factory=set)
    sources: dict[OutputKey, str] = field(default_factory=dict)
    expected: dict[OutputKey, str] = field(default_factory=dict)
    confirmed: dict[OutputKey, tuple[int, int, str]] = field(default_factory=dict)
    missing: Counter[str] = field(default_factory=Counter)
    conflicts: list[dict[str, str]] = field(default_factory=list)
    retry: set[OutputKey] | None = None
    deferred: set[OutputKey] = field(default_factory=set)
    kept: dict[OutputKey, str] = field(default_factory=dict)


def can_retry(run: ExportRun) -> bool:
    return run.status in ("done", "error") and not run.cleanup and bool(run.recovery_inputs)


def inspect(session: Session, run: ExportRun, plan: ExportPlan, *, failed_only: bool = False) -> Recovery:
    if run.cleanup or not run.recovery_inputs or run.status == "running":
        raise fail(409, "export.recovery_unavailable")
    rows = session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
    if run.status == "done" and not any(i.status in (*FAILED, "cancelled") for i in rows):
        raise fail(409, "export.recovery_unavailable")
    if plan.error_count or plan.recovery_signature != run.recovery_inputs.get("signature"):
        raise fail(409, "export.recovery_changed")
    result = _inspect_failures(run, plan, rows) if failed_only else Recovery()
    result.previously_verified = {
        (r.destination, r.path) for r in rows if r.kind == "track" and r.output_sha256
        and (r.status == "verified" or (r.status == "skipped" and code_of(r.message) == "export.previously_verified"))
    }
    result.previously_written = {
        (r.destination, r.path) for r in rows if r.kind == "track" and r.output_sha256 and not r.verify_enabled
        and (r.status == "written" or (r.status == "skipped" and code_of(r.message) == "export.previously_written"))
    }
    result.sources = {(r.destination, r.path): r.source_sha256 for r in rows if r.source_sha256}
    if failed_only:
        return result
    for row in rows:
        if code_of(row.message) == "export.cover_shared":
            continue
        path = resolve_inside(plan.bases[row.destination], row.path)
        try:
            if not lexists(path):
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


def _inspect_failures(run: ExportRun, plan: ExportPlan, rows: list[ExportItem]) -> Recovery:
    failed = [row for row in rows if row.status in FAILED]
    if not can_retry(run) or not failed:
        raise fail(409, "export.recovery_unavailable")
    result = Recovery(retry={(row.destination, row.path) for row in failed})
    for row in failed:
        if lexists(plan.bases[row.destination] / row.path):
            raise fail(409, "export.retry_existing", path=row.path)

    # A deferred sidecar may need outputs from the original run as well as the retry.
    affected = {(row.destination, row.album_id) for row in failed}
    for row in rows:
        key = (row.destination, row.path)
        if row.kind == "track" and row.output_sha256 and row.status in ("verified", "written", "skipped"):
            result.expected[key] = row.output_sha256
        if (row.destination, row.album_id) not in affected or row.status in FAILED:
            continue
        code = code_of(row.message)
        base = plan.bases[row.destination]
        path = resolve_inside(base, row.path)
        if row.status == "skipped":
            if code in DEFERRED and not lexists(base / row.path):
                result.deferred.add(key)
            elif code == "export.no_cover" or code == "export.already_present" and path.is_file():
                result.kept[key] = row.message
        if row.output_sha256 and path.is_file():
            try:
                fp = fingerprint(path)
            except OSError:
                continue
            if fp[2] == row.output_sha256:
                result.confirmed[key] = fp
    return result

import type { ExportRun } from "../api/types";

/** What happened after the files were written: MD5, ReplayGain, media server scans and scripts (a failure is a warning, never an export error). */
export function runOutcomeWarnings(r: ExportRun): number {
  return (
    (r.media_servers?.servers.filter((s) => !s.ok).length ?? 0) +
    (r.hooks?.hooks.filter((h) => h.status !== "ok").length ?? 0) +
    (r.replaygain && r.replaygain.warnings.length > 0 ? 1 : 0)
  );
}

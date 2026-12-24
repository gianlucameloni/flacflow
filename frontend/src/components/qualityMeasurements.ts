import { isIntegrityProblem, isSuspectVerdict } from "../lib";
import type { AnalysisData, TrackView, TrackLevels } from "../api/types";
import type { TFn } from "../i18n";

export function qualityFindings(analysis: AnalysisData, t: TFn): string {
  return [...new Set([analysis.verdict, ...(analysis.findings ?? [])])].map((key) => t.dyn("verdict", key)).join(" · ");
}

export function qualityResolution(track: TrackView, rateFormat: Intl.NumberFormat, missing: string): string {
  const rate = track.sample_rate > 0 ? `${rateFormat.format(track.sample_rate / 1000)} kHz` : missing;
  if (track.lossy) return `${track.format_label} · ${rate}`;
  return track.bit_depth > 0 ? `${track.bit_depth} bit · ${rate}` : rate;
}

const CLIP_WARN_RUNS = 10; // same threshold as the backend (core/dynamics.py)

/** True when the levels deserve an attention mark: true peak above 0 dBTP or clipping. */
export const levelsWarn = (lv: TrackLevels | undefined) =>
  !!lv && ((lv.true_peak_db != null && lv.true_peak_db > 0) || lv.clipped_runs > CLIP_WARN_RUNS);

export const reviewReasons = ["stale", "integrity", "failed", "spectral", "levels"] as const;
export const checkStates = ["ok", "unverified", "waiting", "running", "missing", "lossy"] as const;
export type QualityGroup = "review" | (typeof reviewReasons)[number] | (typeof checkStates)[number];

export function albumMeasurements(tracks: TrackView[]) {
  const groups = new Map<QualityGroup, TrackView[]>();
  const ordered = [...tracks].sort((a, b) => (a.disc ?? Infinity) - (b.disc ?? Infinity) || a.position - b.position);
  let checked = 0;
  let eligible = 0;
  let analysed = 0;
  for (const track of ordered) {
    const { integrity, analysis } = track;
    const add = (group: QualityGroup) => {
      const bucket = groups.get(group) ?? [];
      bucket.push(track);
      groups.set(group, bucket);
    };
    const applicable = !track.lossy && analysis.status !== "na";
    if (applicable) eligible++;
    else add("lossy");
    if (integrity.stale) {
      add("stale");
      add("review");
      continue;
    }
    const broken = isIntegrityProblem(integrity.status);
    if (broken) add("integrity");
    if (integrity.status === "ok") add("ok");
    if (integrity.status === "unverifiable") add("unverified");
    if (["ok", "corrupt", "unverifiable"].includes(integrity.status)) checked++;
    for (const status of ["pending", "running"] as const) {
      if (integrity.status === status || (applicable && analysis.status === status)) {
        add(status === "pending" ? "waiting" : "running");
      }
    }
    const failed = applicable && analysis.status === "error";
    if (failed) add("failed");
    const data = applicable && analysis.status === "done" ? analysis.data : null;
    if (data) analysed++;
    const levels = data?.levels;
    if (
      applicable &&
      analysis.status === "done" &&
      (data?.cutoff_hz == null || levels?.dr == null || levels.true_peak_db == null || levels.clipped_runs == null)
    ) {
      add("missing");
    }
    const spectral = data && [data.verdict, ...(data.findings ?? [])].some(isSuspectVerdict);
    const warning = levelsWarn(levels);
    if (spectral) add("spectral");
    if (warning) add("levels");
    if (broken || failed || spectral || warning) add("review");
  }
  return { ordered, groups, checked, eligible, analysed };
}

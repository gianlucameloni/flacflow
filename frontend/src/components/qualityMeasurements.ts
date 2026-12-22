import type { AnalysisData, TrackView } from "../api/types";
import type { TFn } from "../i18n";

export function qualityFindings(analysis: AnalysisData, t: TFn): string {
  return [...new Set([analysis.verdict, ...(analysis.findings ?? [])])].map((key) => t.dyn("verdict", key)).join(" · ");
}

export function qualityResolution(track: TrackView, rateFormat: Intl.NumberFormat, missing: string): string {
  const rate = track.sample_rate > 0 ? `${rateFormat.format(track.sample_rate / 1000)} kHz` : missing;
  if (track.lossy) return `${track.format_label} · ${rate}`;
  return track.bit_depth > 0 ? `${track.bit_depth} bit · ${rate}` : rate;
}

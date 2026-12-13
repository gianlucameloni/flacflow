import type { TrackView, Verdict } from "../api/types";
import type { TFn } from "../i18n";

export function qualityVerdictLabel(verdict: Verdict, t: TFn): string {
  if (verdict === "hires_ok") return t("qualityReport.highFrequencies");
  if (verdict === "fake_24bit") return t("qualityReport.paddedBits");
  return t.dyn("verdict", verdict);
}

export function qualityResolution(track: TrackView, rateFormat: Intl.NumberFormat, missing: string): string {
  const rate = track.sample_rate > 0 ? `${rateFormat.format(track.sample_rate / 1000)} kHz` : missing;
  if (track.lossy) return `${track.format_label} · ${rate}`;
  return track.bit_depth > 0 ? `${track.bit_depth} bit · ${rate}` : rate;
}

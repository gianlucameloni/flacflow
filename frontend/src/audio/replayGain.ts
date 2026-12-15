import type { Tags } from "../api/types";
import { lookup } from "../grid/tags";

export type ReplayGainMode = "off" | "track" | "album";
export type AppliedReplayGain = { level: number; kind: Exclude<ReplayGainMode, "off"> | null };

function tagNumber(tags: Tags, name: string, units = "") {
  const value = lookup(tags, name)?.[0]?.trim();
  if (!value) return undefined;
  if (!new RegExp(`^[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)${units}$`, "i").test(value)) return undefined;
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : undefined;
}

/** ReplayGain 2.0 targets −18 LUFS. Opus R128 tags use Q7.8 dB relative to −23 LUFS. */
export function resolveReplayGain(tags: Tags | undefined, mode: ReplayGainMode): AppliedReplayGain {
  if (!tags || mode === "off") return { level: 1, kind: null };
  for (const kind of mode === "album" ? ["ALBUM", "TRACK"] : ["TRACK"]) {
    const db = tagNumber(tags, `REPLAYGAIN_${kind}_GAIN`, "(?:\\s*dB)?");
    const r128 = tagNumber(tags, `R128_${kind}_GAIN`);
    const gain = db ?? (r128 !== undefined && Number.isInteger(r128) && r128 >= -32768 && r128 <= 32767 ? r128 / 256 + 5 : undefined);
    if (gain === undefined || Math.abs(gain) > 60) continue;
    const peak = tagNumber(tags, `REPLAYGAIN_${kind}_PEAK`);
    const level = 10 ** (gain / 20);
    // Avoid boosting without peak information. Apply all tagged attenuation.
    return { level: Math.min(level, peak !== undefined && peak > 0 ? 1 / peak : 1),
      kind: kind === "ALBUM" ? "album" : "track" };
  }
  return { level: 1, kind: null };
}

export function replayGainLevel(tags: Tags | undefined, mode: ReplayGainMode): number {
  return resolveReplayGain(tags, mode).level;
}

export function replayGainTrackPeak(tags: Tags | undefined): number | undefined {
  const peak = tags && tagNumber(tags, "REPLAYGAIN_TRACK_PEAK");
  return peak !== undefined && peak > 0 ? 20 * Math.log10(peak) : undefined;
}

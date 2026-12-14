import type { Tags } from "../api/types";
import { lookup } from "../grid/tags";

export type ReplayGainMode = "off" | "track" | "album";

function tagNumber(tags: Tags, name: string, units = "") {
  const value = lookup(tags, name)?.[0]?.trim();
  if (!value) return undefined;
  if (!new RegExp(`^[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)${units}$`, "i").test(value)) return undefined;
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : undefined;
}

/** ReplayGain 2.0 targets −18 LUFS. Opus R128 tags use Q7.8 dB relative to −23 LUFS. */
export function replayGainLevel(tags: Tags | undefined, mode: ReplayGainMode): number {
  if (!tags || mode === "off") return 1;
  for (const kind of mode === "album" ? ["ALBUM", "TRACK"] : ["TRACK"]) {
    const db = tagNumber(tags, `REPLAYGAIN_${kind}_GAIN`, "(?:\\s*dB)?");
    const r128 = tagNumber(tags, `R128_${kind}_GAIN`);
    const gain = db ?? (r128 !== undefined && Number.isInteger(r128) && r128 >= -32768 && r128 <= 32767 ? r128 / 256 + 5 : undefined);
    if (gain === undefined || Math.abs(gain) > 60) continue;
    const peak = tagNumber(tags, `REPLAYGAIN_${kind}_PEAK`);
    const level = 10 ** (gain / 20);
    // Avoid boosting without peak information. Apply all tagged attenuation.
    return Math.min(level, peak !== undefined && peak > 0 ? 1 / peak : 1);
  }
  return 1;
}

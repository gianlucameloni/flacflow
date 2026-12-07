import type { AlbumSummary } from "./api/types";
import type { Tone } from "./components/ui/Badge";
import { labelMap, tNow, translate } from "./i18n";

export { fmtDateTime, fmtDay, fmtNumber, fmtSize, formatKhz } from "./i18n";

export const WARNING_LABELS = labelMap("warning");

/** Album warning tones: missing data = warn, purely informative = neutral. */
export const WARNING_TONE: Record<string, Tone> = {
  no_cover: "warn",
  mixed_format: "neutral",
  missing_title: "warn",
  missing_tracknumber: "warn",
  disc_from_folder: "neutral",
  mixed_album_tag: "warn",
  cover_folder_only: "warn",
};

/** Album warnings plus the derived "cover only in the folder" one (no track embeds a cover, an image sits next to them). */
export function albumWarnings(a: AlbumSummary): string[] {
  return a.cover === "file" ? [...a.warnings, "cover_folder_only"] : a.warnings;
}

export function formatDuration(sec: number): string {
  const s = Math.round(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`
    : `${m}:${String(r).padStart(2, "0")}`;
}

export function albumTitle(a: AlbumSummary): string {
  return a.name ?? a.folder_name;
}

export const INTEGRITY_LABEL = labelMap("integrity");

export function isIntegrityProblem(status: string): boolean {
  return status === "corrupt" || status === "unverifiable" || status === "error";
}

export const VERDICT_LABEL = labelMap("verdict");

/** Short album-badge texts (the check / warning icon is rendered next to them). */
export const VERDICT_BADGE = labelMap("verdictBadge");

/** One tone per verdict, used everywhere (album badge, grid cell, spectrogram dialog). */
export const VERDICT_TONE: Record<string, Tone> = {
  hires_ok: "ok",
  cd_ok: "ok",
  inconclusive: "neutral",
  upsampled: "warn",
  lossy_source: "warn",
  fake_24bit: "warn",
};

export const CONFIDENCE_LABEL = labelMap("confidence");

export const ANALYSIS_STATUS_LABEL = labelMap("analysisStatus");

export const heuristicNote = () => translate("common.heuristicNote");

export function isSuspectVerdict(v: string | null | undefined): boolean {
  return v === "upsampled" || v === "lossy_source" || v === "fake_24bit";
}

/**
 * One-line summary of a raw `flac -t` message in the interface language; the technical text stays available
 * to the caller (tooltip / <details>). Messages the backend already writes in Italian are returned unchanged.
 */
export function flacSummary(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const m = raw.toLowerCase();
  if (m.includes("md5") && (m.includes("mismatch") || m.includes("signature"))) return translate("flac.md5Mismatch");
  if (m.includes("lost_sync") || m.includes("lost sync")) return translate("flac.lostSync");
  if (m.includes("crc")) return translate("flac.crcError");
  if (m.includes("end_of_stream") || m.includes("premature") || m.includes("truncated")) return translate("flac.truncated");
  if (m.includes("not_flac") || m.includes("not a valid flac") || m.includes("unparseable") || m.includes("invalid")) return translate("flac.notFlac");
  if (m.includes("decoder error") || m.includes("error while decoding") || m.includes("decoding")) return translate("flac.decodeError");
  return raw;
}

/** True when `flacSummary` replaced the raw text (so the raw text is worth showing as technical detail). */
export function hasTechnicalDetail(raw: string | null | undefined): boolean {
  return !!raw && flacSummary(raw) !== raw;
}

// ---- texts the backend sends with a rule type or a notification event: the catalog first (so they follow the
// interface language), the text the backend sent as the fallback for anything the catalog does not know.
const dyn = (prefix: string, part: string, fallback: string) => tNow().dyn(prefix, part, fallback);
export const ruleTypeLabel = (info: { type: string; label: string }) => dyn(`rule.${info.type}`, "label", info.label);
export const ruleTypeDescription = (info: { type: string; description: string }) => dyn(`rule.${info.type}`, "description", info.description);
export const ruleFieldLabel = (type: string | undefined, f: { name: string; label: string }) => dyn(`rule.${type}.${f.name}`, "label", f.label);
export const ruleFieldHelp = (type: string | undefined, f: { name: string; help: string }) => dyn(`rule.${type}.${f.name}`, "help", f.help);
export const ruleOptionLabel = (type: string | undefined, field: string, o: { value: string; label: string }) => dyn(`rule.${type}.${field}.o`, o.value, o.label);
export const notificationEventLabel = (id: string, fallback: string) => dyn("notifEvent", id, fallback);

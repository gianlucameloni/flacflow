import type { AlbumSummary } from "./api/types";
import type { Tone } from "./components/ui/Badge";

export const WARNING_LABELS: Record<string, string> = {
  no_cover: "Senza copertina",
  mixed_format: "Formati misti",
  missing_title: "Titoli mancanti",
  missing_tracknumber: "N. traccia mancante",
  disc_from_folder: "Disco dalla cartella",
  mixed_album_tag: "Tag ALBUM diversi",
  cover_folder_only: "Copertina solo nella cartella",
};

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

export const INTEGRITY_LABEL: Record<string, string> = {
  pending: "Non ancora verificato",
  running: "Verifica in corso",
  ok: "Integro",
  corrupt: "Corrotto",
  unverifiable: "Non verificabile",
  error: "Controllo non riuscito",
};

export function isIntegrityProblem(status: string): boolean {
  return status === "corrupt" || status === "unverifiable" || status === "error";
}

export const VERDICT_LABEL: Record<string, string> = {
  hires_ok: "Hi-Res autentico",
  cd_ok: "Qualità CD coerente",
  inconclusive: "Non conclusivo",
  upsampled: "Upsampling?",
  lossy_source: "Possibile lossy",
  fake_24bit: "Falso 24 bit?",
};

/** Short album-badge texts (the check / warning icon is rendered next to them). */
export const VERDICT_BADGE: Record<string, string> = {
  hires_ok: "Hi-Res autentico",
  cd_ok: "CD coerente",
  inconclusive: "Non conclusivo",
  upsampled: "Upsampling?",
  lossy_source: "Possibile lossy",
  fake_24bit: "Falso 24 bit?",
};

/** One tone per verdict, used everywhere (album badge, grid cell, spectrogram dialog). */
export const VERDICT_TONE: Record<string, Tone> = {
  hires_ok: "ok",
  cd_ok: "ok",
  inconclusive: "neutral",
  upsampled: "warn",
  lossy_source: "warn",
  fake_24bit: "warn",
};

export const CONFIDENCE_LABEL: Record<string, string> = { high: "alta", medium: "media", low: "bassa" };

export const ANALYSIS_STATUS_LABEL: Record<string, string> = {
  pending: "Non analizzato",
  running: "Analisi in corso",
  done: "Analizzato",
  error: "Analisi non riuscita",
};

export const HEURISTIC_NOTE = "Indicazione euristica, non una certezza: non blocca mai l'export.";

export function isSuspectVerdict(v: string | null | undefined): boolean {
  return v === "upsampled" || v === "lossy_source" || v === "fake_24bit";
}

export function formatKhz(hz: number | null | undefined): string {
  return hz == null ? "—" : `${(hz / 1000).toFixed(1).replace(".", ",")} kHz`;
}

export const fmtDay = (iso: string) =>
  new Date(iso).toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit", year: "numeric" });
export const fmtDateTime = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })
    : "";

/** "1 traccia" / "3 tracce" (the count is included). */
export function plural(n: number | undefined, sing: string, plur: string): string {
  n = n ?? 0;
  return `${n} ${n === 1 ? sing : plur}`;
}

/**
 * Italian one-line summary of a raw `flac -t` message; the technical text stays available to the caller
 * (tooltip / <details>). Messages the backend already writes in Italian are returned unchanged.
 */
export function flacSummary(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const m = raw.toLowerCase();
  if (m.includes("md5") && (m.includes("mismatch") || m.includes("signature"))) return "L'impronta MD5 dell'audio non corrisponde: il file è alterato";
  if (m.includes("lost_sync") || m.includes("lost sync")) return "Sincronizzazione persa: dati audio danneggiati";
  if (m.includes("crc")) return "Errore CRC in un frame audio: dati danneggiati";
  if (m.includes("end_of_stream") || m.includes("premature") || m.includes("truncated")) return "File troncato: la fine del flusso audio manca";
  if (m.includes("not_flac") || m.includes("not a valid flac") || m.includes("unparseable") || m.includes("invalid")) return "Non è un file FLAC valido o l'intestazione è danneggiata";
  if (m.includes("decoder error") || m.includes("error while decoding") || m.includes("decoding")) return "Errore durante la decodifica dell'audio";
  return raw;
}

/** True when `flacSummary` replaced the raw text (so the raw text is worth showing as technical detail). */
export function hasTechnicalDetail(raw: string | null | undefined): boolean {
  return !!raw && flacSummary(raw) !== raw;
}

/** Human size in decimal units ("1,2 GB"). */
export function fmtSize(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1).replace(".", ",")} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace(".", ",")} MB`;
  return `${Math.max(1, Math.round(n / 1e3))} kB`;
}

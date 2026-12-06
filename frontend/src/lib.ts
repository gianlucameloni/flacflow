import type { AlbumSummary } from "./api/types";

export const WARNING_LABELS: Record<string, string> = {
  no_cover: "Senza copertina",
  mixed_format: "Formati misti",
  missing_title: "Titoli mancanti",
  missing_tracknumber: "N. traccia mancante",
  disc_from_folder: "Disco dalla cartella",
  mixed_album_tag: "Tag ALBUM diversi",
};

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

export const INTEGRITY_ICON: Record<string, string> = {
  pending: "…",
  running: "⟳",
  ok: "✓",
  corrupt: "✕",
  unverifiable: "?",
  error: "!",
};

export function isIntegrityProblem(status: string): boolean {
  return status === "corrupt" || status === "unverifiable" || status === "error";
}

export const VERDICT_LABEL: Record<string, string> = {
  hires_ok: "Hi-Res autentico",
  cd_ok: "Qualità CD coerente",
  inconclusive: "Non conclusivo",
  upsampled: "Probabile upsampling",
  lossy_source: "Probabile sorgente lossy",
  fake_24bit: "Falso 24 bit",
};

/** Short album-badge texts. */
export const VERDICT_BADGE: Record<string, string> = {
  hires_ok: "Hi-Res ✓",
  cd_ok: "CD ✓",
  inconclusive: "Analisi non conclusiva",
  upsampled: "Upsampled?",
  lossy_source: "Lossy?",
  fake_24bit: "Falso 24 bit?",
};

export const VERDICT_ICON: Record<string, string> = {
  hires_ok: "✓",
  cd_ok: "✓",
  inconclusive: "–",
  upsampled: "⚠",
  lossy_source: "⚠",
  fake_24bit: "⚠",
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
  new Date(iso).toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit" });
export const fmtDateTime = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })
    : "";

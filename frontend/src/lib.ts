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

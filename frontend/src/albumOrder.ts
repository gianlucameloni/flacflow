import type { AlbumSummary } from "./api/types";

const names = new Intl.Collator(undefined, { numeric: true, sensitivity: "accent" });

export function albumsByArtist(albums: readonly AlbumSummary[]) {
  return [...albums].sort((a, b) => {
    const artist = a.artist?.trim() || "";
    const other = b.artist?.trim() || "";
    return Number(!artist) - Number(!other)
      || names.compare(artist, other)
      || names.compare(a.name?.trim() || a.folder_name, b.name?.trim() || b.folder_name)
      || names.compare(a.folder_rel, b.folder_rel)
      || a.id - b.id;
  });
}

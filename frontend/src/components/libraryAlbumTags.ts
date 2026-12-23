import type { LibraryAlbumTrack, LibraryMetadata, Tags } from "../api/types";

const common = [
  "ALBUM", "ALBUMARTIST", "ALBUMARTISTS", "ALBUMARTISTS_INTL", "DATE", "ORIGINALDATE", "GENRE", "LABEL", "CATALOGNUMBER",
  "BARCODE", "COMPILATION", "DISCTOTAL", "MEDIA", "RELEASECOUNTRY", "SOURCE", "PROVIDER", "PUBLISHER",
  "ALBUMARTISTSORT", "ALBUMSORT", "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "MUSICBRAINZ_ALBUMARTISTID",
  "ALBUM_INTL", "ALBUM_ORIGINAL", "ALBUMARTIST_INTL", "ALBUMARTIST_ORIGINAL", "REPLAYGAIN_ALBUM_GAIN", "REPLAYGAIN_ALBUM_PEAK",
];
const perTrack = [
  "TITLE", "ARTIST", "ARTISTS", "ARTISTS_INTL", "DISCNUMBER", "TRACKNUMBER", "TRACKTOTAL", "DISCSUBTITLE", "ISRC",
  "COMPOSER", "PERFORMER", "CONDUCTOR", "PRODUCER", "REMIXER", "LYRICS", "SYNCEDLYRICS", "WORK", "GROUPING",
  "ARTISTSORT", "TITLESORT", "COMMENT", "COPYRIGHT", "ENCODER", "ENCODEDBY", "BPM", "TITLE_INTL", "TITLE_ORIGINAL",
  "ARTIST_INTL", "ARTIST_ORIGINAL", "MUSICBRAINZ_TRACKID", "MUSICBRAINZ_ARTISTID", "MUSICBRAINZ_RELEASETRACKID",
  "REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK", "R128_TRACK_GAIN", "R128_ALBUM_GAIN",
];
const known = new Set([...common, ...perTrack]);
export const position = (tr: LibraryAlbumTrack) => [tr.disc, tr.track ?? "–"].filter(n => n != null).join(".");
export const filename = (path: string) => path.split(/[\\/]/).at(-1) || path;

export function albumTags(tracks: LibraryAlbumTrack[], metadata?: LibraryMetadata) {
  const album = new Set([...common, ...(metadata?.album_fields ?? [])]);
  const rows = tracks.map(tr => {
    const file = metadata?.tags[tr.id];
    const tags: Tags = Object.create(null);
    for (const [k, values] of Object.entries(file ?? tr.tags)) {
      if (values.some(v => v.trim())) (tags[k.toUpperCase()] ??= []).push(...values);
    }
    return { tr, tags, partial: !!metadata && !file };
  });
  const keys = new Set(rows.flatMap(r => Object.keys(r.tags)));
  const ordered = [...common, ...perTrack].filter(k => keys.has(k)).concat([...keys].filter(k => !known.has(k)).sort());
  const fields = ordered.map(key => {
    // Preserve order and boundaries. A single credit with punctuation is not a list of artists.
    const groups = new Map<string, { values: string[]; tracks: LibraryAlbumTrack[] }>();
    let missing = 0, unknown = 0;
    for (const { tags, tr, partial } of rows) {
      if (partial) { unknown++; continue; }
      const values = tags[key] ?? [];
      if (!values.length) missing++;
      const signature = JSON.stringify(values);
      const group = groups.get(signature) ?? { values, tracks: [] };
      group.tracks.push(tr);
      groups.set(signature, group);
    }
    const count = rows.length - missing - unknown;
    const variants = groups.size - Number(missing > 0);
    const majority = [...groups.values()].find(g => g.values.length && g.tracks.length > count / 2);
    const uniform = !unknown && !missing && variants === 1;
    return { key, album: album.has(key), custom: !known.has(key), groups: [...groups.values()], count, variants,
      missing, unknown, uniform, majority: majority?.values,
      warning: album.has(key) && (missing > 0 || variants > 1) };
  });
  return { rows, fields };
}
export type AlbumTags = ReturnType<typeof albumTags>;
export type AlbumRow = AlbumTags["rows"][number];

// A genre represents the album only if it occurs on more than half of all tracks.
// Count each value independently, even when a file repeats a genre.
export function albumGenres(rows: AlbumRow[]) {
  const counts = new Map<string, number>();
  for (const row of rows) {
    if (row.partial) continue;
    for (const value of new Set(row.tags.GENRE)) {
      if (value.trim()) counts.set(value, (counts.get(value) ?? 0) + 1);
    }
  }
  return [...counts].filter(([, count]) => count > rows.length / 2);
}

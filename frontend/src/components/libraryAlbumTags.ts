import type { LibraryAlbumTrack, LibraryMetadata, MetadataCategory, Tags } from "../api/types";

export const categories = ["albumTags", "trackTags", "artistic", "technical", "identifiers", "custom"] as const;
export const position = (tr: LibraryAlbumTrack) => [tr.disc, tr.track ?? "–"].filter(n => n != null).join(".");
export const filename = (path: string) => path.split(/[\\/]/).at(-1) || path;

export function albumTags(tracks: LibraryAlbumTrack[], metadata?: LibraryMetadata) {
  const album = new Set(metadata?.album_fields);
  const policy = metadata?.policy;
  const kind = new Map<string, MetadataCategory>();
  for (const category of categories) {
    if (category === "custom") continue;
    for (const key of policy?.groups[category] ?? []) kind.set(key, category);
  }
  const rows = tracks.map(tr => {
    const file = metadata?.tags[tr.id];
    const tags: Tags = Object.create(null);
    for (const [k, values] of Object.entries(file ?? tr.tags)) {
      if (values.some(v => v.trim())) (tags[k.toUpperCase()] ??= []).push(...values);
    }
    return { tr, tags, partial: !!metadata && !file };
  });
  const keys = new Set(rows.flatMap(r => Object.keys(r.tags)));
  if (rows.some(row => !row.partial)) {
    for (const key of policy?.required ?? []) keys.add(key);
  }
  const ordered = [...kind.keys()].filter(k => keys.has(k)).concat([...keys].filter(k => !kind.has(k)).sort());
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
    const category = kind.get(key) ?? "custom";
    const required = !!policy?.required.includes(key);
    const note = missing > 0 && !!policy?.recommended.includes(key);
    const inconsistent = album.has(key) && variants > 1;
    return { key, album: album.has(key), category, custom: category === "custom", groups: [...groups.values()], count, variants,
      missing, unknown, uniform, majority: majority?.values,
      required, note, inconsistent, warning: inconsistent || (required && missing > 0) };
  });
  return { rows, fields, classified: !!policy, credits: policy?.credits ?? [] };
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

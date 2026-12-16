import type { AlbumDiff, TagDiffEntry, TrackDiff } from "../api/types";

export const filters = ["all", "added", "changed", "removed", "pictures"] as const;
export type Filter = (typeof filters)[number];

type Change =
  { kind: TagDiffEntry["kind"]; entry: TagDiffEntry } | { kind: "pictures"; pictures: NonNullable<TrackDiff["pictures"]> };

export type DiffGroup = Change & { tracks: TrackDiff[]; id: string };

/** A group is confined to one album/preview. Preserve spelling, order, empty strings
 * and value boundaries. Presentation strings such as "A ; B" aren't identities. */
export function groupDiff(album: AlbumDiff) {
  const groups = new Map<string, DiffGroup>();
  const counts = { all: 0, added: 0, removed: 0, changed: 0, pictures: 0 };
  const append = (track: TrackDiff, id: string, change: Change) => {
    const group = groups.get(id);
    if (group) {
      group.tracks.push(track);
    } else {
      groups.set(id, { ...change, id, tracks: [track] });
      counts[change.kind]++;
      counts.all++;
    }
  };
  for (const track of album.tracks) {
    for (const entry of track.tags) {
      const { kind, old_key, key, old, new: next } = entry;
      append(track, JSON.stringify([kind, old_key, key, old, next]), { kind, entry });
    }
    const pictures = track.pictures;
    if (pictures) {
      const key = [pictures.before, pictures.after].map((side) => side.map((p) => [p.type, p.hash]));
      append(track, JSON.stringify(["pictures", ...key]), { kind: "pictures", pictures });
    }
  }
  return { groups: Array.from(groups.values()), counts };
}

/** Counts actual changes even when many identical ones collapse into a single row. */
export function totals(albums: AlbumDiff[]) {
  let tags = 0,
    pictures = 0,
    profiles = 0;
  for (const album of albums) {
    if (album.provider_id !== album.assigned_provider_id) profiles++;
    for (const track of album.tracks) {
      tags += track.tags.length;
      if (track.pictures) pictures++;
    }
  }
  return { tags, pictures, profiles };
}

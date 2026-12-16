import type { EditionEvidence } from "../api/types";

type Track = EditionEvidence["tracks"][number] & { id?: number };
type Pair = { left?: Track; right?: Track; verified?: boolean; reason?: string };

/** Prefer the server alignment. For two catalogues, compare only unique positions.
 * Unplaced tracks stay visible without inventing a counterpart by list index. */
export function editionRows(left: Track[], right: Track[], alignment?: EditionEvidence["alignment"]): Pair[] {
  const pos = (t: Track) => t.number == null ? "" : `${t.disc ?? 1}/${t.number}`;
  function unique(list: Track[]) {
    const indices = new Map<string, number>();
    list.forEach((t, i) => {
      const key = pos(t);
      if (key) indices.set(key, indices.has(key) ? -1 : i);
    });
    return indices;
  }
  const byId = new Map(alignment?.map((row) => [row.local_id, row]));
  const a = unique(left);
  const b = unique(right);
  const used = new Set<number>();
  const pairs: Pair[] = left.map((track, i) => {
    const match = track.id != null ? byId.get(track.id) : undefined;
    const index = alignment?.length ? match?.remote_index : a.get(pos(track)) === i ? b.get(pos(track)) : null;
    if (index == null || !right[index] || used.has(index)) return { left: track, ...(match && { reason: match.reason }) };
    used.add(index);
    return { left: track, right: right[index], verified: match?.verified, reason: match?.reason };
  });
  right.forEach((track, i) => {
    if (!used.has(i)) pairs.push({ right: track });
  });
  return pairs;
}

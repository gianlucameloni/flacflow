import type { PurchaseComparison, PurchaseTrack } from "../api/types";

export type Lists = Pick<PurchaseComparison, "left" | "right">;
export type Pairs = Record<number, number | null>;
export type Row = {
  a?: Lists["left"][number];
  b?: PurchaseTrack;
  reason: string;
  suggested?: boolean;
  status: "audio" | "recording" | "likely" | "alternate" | "manual" | "uncertain" | "extra";
};

export function title(track: PurchaseTrack) {
  return [track.title, ...["TITLE_ORIGINAL", "TITLE_INTL"].flatMap(key => track.tags[key] ?? [])]
    .filter((name, i, names) => name && names.indexOf(name) === i).join(" · ");
}

export function alignment(data: Lists, pairs: Pairs, edited: Set<number>): Row[] {
  const right = new Map(data.right.map(row => [row.id, row]));
  const taken = new Set(Object.values(pairs));
  const rows: Row[] = data.left.map(a => {
    const hint = a.suggestion ?? a.comparison?.id;
    const pending = !pairs[a.id] && !edited.has(a.id) && hint && !taken.has(hint);
    const b = right.get(pending ? hint : pairs[a.id] ?? -1);
    if (!b) {
      const review = a.review || a.reason === "uncertain" || edited.has(a.id) || hint || a.target;
      return { a, status: review ? "uncertain" : "extra", reason: "unmatched" };
    }
    const reason = b.id === a.target || b.id === a.suggestion ? a.reason :
      b.id === a.comparison?.id ? a.comparison.reason : "manual";
    const status = reason === "audio" || reason === "manual" || reason === "alternate" ? reason :
      reason === "MUSICBRAINZ_TRACKID" || reason === "ISRC" ? "recording" : "likely";
    return { a, b, reason, status, suggested: !!pending };
  });
  // Insert right-only tracks beside the next aligned track, including bonus tracks in the middle.
  const paired = new Map(rows.flatMap(r => r.b ? [[r.b.id, r] as const] : []));
  const detached = new Set(data.left.map(a => a.target ?? a.suggestion ?? a.comparison?.id));
  const before = new Map<Row | undefined, Row[]>();
  let next: Row | undefined;
  for (const b of [...data.right].reverse()) {
    if (paired.has(b.id)) { next = paired.get(b.id); continue; }
    const list = before.get(next) ?? [];
    list.push({ b, reason: "unmatched", status: b.review || detached.has(b.id) ? "uncertain" : "extra" });
    before.set(next, list);
  }
  return rows.flatMap(row => [...(before.get(row) ?? []).reverse(), row]).concat((before.get(undefined) ?? []).reverse());
}

export function moved({a, b}: Row) {
  return !!a && !!b && (a.number !== b.number || a.disc !== b.disc);
}

export function musical({a, b, status}: Row) {
  return !a || !b || status === "alternate" || status === "manual" || status === "uncertain" ||
    title(a) !== title(b) || Math.abs(a.duration - b.duration) > 2 ||
    ["MASTERING", "REMASTERDATE", "ARTIST"].some(key => a.tags[key]?.join() !== b.tags[key]?.join());
}

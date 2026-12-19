import type { TrackRow } from "../api/types";

export type GridMode = "album" | "all";

export interface GridLayout {
  /** saved column order (ids); unknown/new columns are appended in default order */
  order: string[];
  hidden: string[];
  /** custom tag columns added with "+ Colonna" (shown even when no track has the tag) */
  custom: string[];
  /** default-hidden columns the user turned on */
  shown?: string[];
  /** column widths in px set by the user (resize handle); columns without an entry use their default width */
  widths?: Record<string, number>;
  /** Grouped views created with the Title-first default also keep it after width-only changes. */
  pathAfterTitle?: true;
}
export const EMPTY_LAYOUT: GridLayout = { order: [], hidden: [], custom: [], pathAfterTitle: true };

/** Columns that start hidden (available in the column chooser): the check results, which only matter when a track
 * is not OK (the File cell shows an icon then). The user opts in from the Columns menu (layout.shown). */
export const DEFAULT_HIDDEN = new Set(["_integrity", "_analysis"]);
/** Tag columns that are hidden by default while there is nothing to tell: the disc ones of a single-disc album. */
export const DISC_COLUMNS = new Set(["tag:DISCNUMBER", "tag:DISCTOTAL"]);
/** True when the tracks span more than one disc of some album. */
export function isMultiDisc(tracks: readonly TrackRow[]): boolean {
  const discs = new Map<number, Set<number>>();
  for (const t of tracks) {
    const set = discs.get(t.album_id) ?? new Set<number>();
    set.add(t.disc ?? 1);
    discs.set(t.album_id, set);
  }
  return [...discs.values()].some((s) => s.size > 1);
}
/** A column is hidden when the user hid it, or by default (check columns; DISC on a single disc) unless the user
 * turned it on (`shown`). Layouts saved before these defaults keep what they customised: only `hidden` and `shown`
 * entries count, everything else follows the new defaults. */
export const isColumnHidden = (l: GridLayout, id: string, multidisc = true): boolean =>
  l.hidden.includes(id) || ((DEFAULT_HIDDEN.has(id) || (!multidisc && DISC_COLUMNS.has(id))) && !(l.shown ?? []).includes(id));
export function withHidden(l: GridLayout, id: string, hidden: boolean): GridLayout {
  const shown = (l.shown ?? []).filter((s) => s !== id);
  return {
    ...l,
    hidden: hidden ? [...new Set([...l.hidden, id])] : l.hidden.filter((h) => h !== id),
    shown: hidden ? shown : [...shown, id],
  };
}

export const tagColId = (key: string) => `tag:${key.toUpperCase()}`;

export function orderedColumnIds(layout: GridLayout, available: string[]): string[] {
  const avail = new Set(available);
  const saved = layout.order.filter((id) => avail.has(id));
  const savedSet = new Set(saved);
  return [...saved, ...available.filter((id) => !savedSet.has(id))];
}

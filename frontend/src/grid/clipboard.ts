import { parseTsv } from "./tags";

/**
 * Internal "rich" clipboard of the grid. The system clipboard only carries TSV text; the exact
 * values (multi-value tags, "; " inside a value, pictures) are kept here and used on paste when
 * the system clipboard text is still the text we put there.
 */
export type ClipCell =
  | { kind: "tag"; values: string[] }
  | { kind: "cover"; hash: string; width: number; height: number }
  | { kind: "empty"; from?: "tag" | "cover" }
  | { kind: "text"; value: string };

export interface ClipPayload {
  text: string;
  cells: ClipCell[][];
}

let stored: ClipPayload | null = null;

export function setClipboardPayload(p: ClipPayload | null) {
  stored = p;
}

export function getClipboardPayload(): ClipPayload | null {
  return stored;
}

/** Cells for a pasted text: the rich payload if the text is the one we copied, else TSV. */
export function cellsFromText(text: string): ClipCell[][] {
  if (stored && stored.text === text) return stored.cells;
  if (text === "") return [];
  return parseTsv(text).map((row) => row.map((value): ClipCell => ({ kind: "text", value })));
}

export const COVER_ONLY_MSG = "Nel campo copertina si può incollare solo una copertina copiata da FlacFlow";
export const NO_COVER_IN_TAG_MSG = "Una copertina non si può incollare in un campo tag";

export function coverText(width: number, height: number): string {
  return `[copertina ${width}×${height}]`;
}

import type { TagOp, Tags, TrackRow } from "../api/types";
import { translate, type MessageKey } from "../i18n";

/** Visible separator for multi-value tags in cells and fields. */
export const SEP = "; ";

export const COMMON_KEYS = [
  "GENRE",
  "COMPOSER",
  "LABEL",
  "ISRC",
  "COPYRIGHT",
  "CATALOGNUMBER",
  "BARCODE",
  "PERFORMER",
  "CONDUCTOR",
  "ORGANIZATION",
  "LYRICIST",
  "COMMENT",
  "ARRANGER",
  "DESCRIPTION",
  "DISCSUBTITLE",
  "ENSEMBLE",
  "LANGUAGE",
  "LOCATION",
  "OPUS",
  "PUBLISHER",
  "REPLAYGAIN_TRACK_GAIN",
  "VERSION",
  "WORK",
  "ALBUMARTIST",
  "ALBUM",
  "ARTIST",
  "DATE",
  "DISCNUMBER",
  "DISCTOTAL",
  "TITLE",
  "TRACKNUMBER",
  "TRACKTOTAL",
];

/** Tags the default pipeline checks (check_required, backend core/providers.py REQUIRED_TAGS): always a column and
 * a field of the side panel, an empty one is highlighted. */
export const REQUIRED_TAGS = ["ALBUMARTIST", "ALBUM", "DATE", "DISCTOTAL", "TRACKTOTAL"];
export const isRequiredTag = (key: string) => FIXED_TAGS.includes(key.toUpperCase()) || REQUIRED_TAGS.includes(key.toUpperCase());

export const FIXED_TAGS = ["DISCNUMBER", "TRACKNUMBER", "TITLE", "ARTIST"];
/** Leave this map empty so every tag column uses the raw tag key as its label. */
export const FIXED_LABELS: Record<string, string> = {};
const PREFERRED = ["ALBUMARTIST", "ALBUM", "DATE"];

/** Vorbis comment field name: printable ASCII 0x20-0x7D except "=". */
export function isValidKey(key: string): boolean {
  return /^[\x20-\x3c\x3e-\x7d]+$/.test(key);
}

export function lookup(tags: Tags, key: string): string[] | undefined {
  const f = key.toUpperCase();
  for (const [k, v] of Object.entries(tags)) if (k.toUpperCase() === f) return v;
  return undefined;
}

export function findKey(tags: Tags, key: string): string | undefined {
  const f = key.toUpperCase();
  return Object.keys(tags).find((k) => k.toUpperCase() === f);
}

/** Union of tag keys across tracks, case-insensitive (first spelling seen wins), fixed ones excluded. */
export function unionKeys(tracks: TrackRow[]): string[] {
  return orderedKeys(tracks.flatMap(track => Object.keys(track.tags)));
}

export function orderedKeys(keys: string[]): string[] {
  const seen = new Map<string, string>();
  for (const k of keys) {
    const f = k.toUpperCase();
    if (!seen.has(f)) seen.set(f, k);
  }
  const folded = [...seen.keys()].filter((f) => !FIXED_TAGS.includes(f));
  const first = PREFERRED.filter((p) => seen.has(p));
  const rest = folded.filter((f) => !PREFERRED.includes(f)).sort();
  return [...first, ...rest].map((f) => seen.get(f) as string);
}

// ---------------------------------------------------------------- multi-value text

export function formatValues(values: string[] | undefined): string {
  return (values ?? []).join(SEP);
}

/** "a; b" -> ["a", "b"]. A `;` not followed by whitespace is part of the value. */
export function parseValues(text: string): string[] {
  const t = text.trim();
  if (t === "") return [];
  return t
    .split(/;\s+/)
    .map((v) => v.trim())
    .filter((v) => v !== "");
}

/** Tags whose value is free multi-line text (lyrics, comments): one value, edited in a textarea, never split on "; ". */
export const MULTILINE_TAGS = ["LYRICS", "SYNCEDLYRICS", "COMMENT"];
export const isMultilineTag = (key: string) => MULTILINE_TAGS.includes(key.toUpperCase());

/** True when the values cannot round-trip through the "; " text form (use the list editor). */
export function needsListEditor(values: string[] | undefined): boolean {
  return (values ?? []).some((v) => /;\s/.test(v) || v !== v.trim() || v === "");
}

// ---------------------------------------------------------------- local op application

export function applyOpsLocal(tags: Tags, ops: TagOp[]): Tags {
  let out: Tags = { ...tags };
  for (const op of ops) {
    const existing = findKey(out, op.key);
    if (op.op === "set") {
      const values = (op.values ?? []).filter((v) => v !== "");
      if (values.length === 0) {
        if (existing !== undefined) {
          const { [existing]: _gone, ...rest } = out;
          out = rest;
        }
      } else out = { ...out, [existing ?? op.key]: values };
    } else if (op.op === "remove") {
      if (existing !== undefined) {
        const { [existing]: _gone, ...rest } = out;
        out = rest;
      }
    } else if (op.op === "rename" && existing !== undefined && op.new_key) {
      const target = findKey(out, op.new_key);
      const next: Tags = {};
      for (const [k, v] of Object.entries(out)) {
        if (k === existing) {
          if (target === undefined || target === existing) next[op.new_key] = v;
        } else if (target !== undefined && k === target && target !== existing) {
          next[k] = [...v, ...(out[existing] ?? [])];
        } else next[k] = v;
      }
      out = next;
    }
  }
  return out;
}

export function modifiedKeys(original: Tags, current: Tags): string[] {
  const out: string[] = [];
  const o = new Map(Object.entries(original).map(([k, v]) => [k.toUpperCase(), [k, v] as const]));
  const c = new Map(Object.entries(current).map(([k, v]) => [k.toUpperCase(), [k, v] as const]));
  for (const [f, [k, v]] of c) {
    const ov = o.get(f);
    if (!ov || ov[0] !== k || ov[1].join("\u0000") !== v.join("\u0000")) out.push(k);
  }
  for (const [f, [k]] of o) if (!c.has(f)) out.push(k);
  return out;
}

// ---------------------------------------------------------------- sorting

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

/** Natural order (2 < 10); empty values sort after everything else. */
export function naturalCompare(a: string, b: string): number {
  if (a === b) return 0;
  if (a === "") return 1;
  if (b === "") return -1;
  return collator.compare(a, b);
}

// ---------------------------------------------------------------- TSV (spreadsheet clipboard)

const needsQuote = /[\t\n\r"]/;

export function toTsv(rows: string[][]): string {
  return rows
    .map((r) => r.map((c) => (needsQuote.test(c) ? `"${c.replace(/"/g, '""')}"` : c)).join("\t"))
    .join("\n");
}

/** Parses TSV as produced by Excel/Sheets/Numbers (quoted fields, CRLF). */
export function parseTsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let i = 0;
  const n = text.length;
  let quoted = false;
  let fieldStart = true;
  while (i < n) {
    const ch = text[i] as string;
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i += 2;
          continue;
        }
        quoted = false;
        i++;
        continue;
      }
      field += ch;
      i++;
      continue;
    }
    if (ch === '"' && fieldStart) {
      quoted = true;
      fieldStart = false;
      i++;
      continue;
    }
    if (ch === "\t") {
      row.push(field);
      field = "";
      fieldStart = true;
      i++;
      continue;
    }
    if (ch === "\r" || ch === "\n") {
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
      fieldStart = true;
      i += ch === "\r" && text[i + 1] === "\n" ? 2 : 1;
      continue;
    }
    field += ch;
    fieldStart = false;
    i++;
  }
  if (field !== "" || row.length > 0 || fieldStart === false) {
    row.push(field);
    rows.push(row);
  }
  return rows;
}

// ---------------------------------------------------------------- misc

export function isTextEntry(el: EventTarget | null): boolean {
  const e = el as HTMLElement | null;
  if (!e) return false;
  if (e.isContentEditable || e.tagName === "TEXTAREA" || e.tagName === "SELECT") return true;
  if (e.tagName !== "INPUT") return false;
  const type = (e as HTMLInputElement).type;
  return !["checkbox", "radio", "button", "submit", "range", "file", "color"].includes(type);
}

export function pictureTypeName(t: number): string {
  return translate(`pictureType.${t}` as MessageKey) !== `pictureType.${t}` ? translate(`pictureType.${t}` as MessageKey) : translate("workspace.pictureTypeN", { n: t });
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

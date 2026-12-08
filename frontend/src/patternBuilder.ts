import { translate, type MessageKey } from "./i18n";

/** Pure logic of the tag_from_path pattern builder (DESIGN 13.5): assignments on a sample string -> Python regex. */

export interface FieldDef {
  id: string;
  label: MessageKey;
  kind: "disc" | "track" | "year" | "text";
}

export const BUILDER_FIELDS: FieldDef[] = [
  { id: "disc", label: "builder.disc", kind: "disc" },
  { id: "track", label: "builder.track", kind: "track" },
  { id: "title", label: "builder.title", kind: "text" },
  { id: "artist", label: "builder.artist", kind: "text" },
  { id: "album", label: "builder.album", kind: "text" },
  { id: "year", label: "builder.year", kind: "year" },
];

export interface Assignment {
  start: number; // inclusive
  end: number; // exclusive
  field: string; // group name (disc, track, title... or a custom tag name)
}

export const GROUP_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;

const SPECIAL = /[.^$*+?{}[\]\\|()]/g;
export const escapeLiteral = (s: string) => s.replace(SPECIAL, "\\$&");

/** Literal text -> regex. Generalized: runs of whitespace -> \s+, dashes -> [-–—], underscore -> [_\s]. */
export function literalToRegex(s: string, generalize: boolean): string {
  if (!generalize) return escapeLiteral(s);
  let out = "";
  for (let i = 0; i < s.length; ) {
    const c = s[i]!;
    if (/\s/.test(c)) {
      while (i < s.length && /\s/.test(s[i]!)) i++;
      out += "\\s+";
    } else if (c === "-" || c === "–" || c === "—") {
      out += "[-–—]";
      i++;
    } else if (c === "_") {
      out += "[_\\s]";
      i++;
    } else {
      out += escapeLiteral(c);
      i++;
    }
  }
  return out;
}

export function fieldKind(field: string): FieldDef["kind"] {
  return BUILDER_FIELDS.find((f) => f.id === field)?.kind ?? "text";
}

export interface Built {
  regex: string;
  /** assignments whose selected text does not look like what the field expects (numbers) */
  notes: string[];
}

/** Slice by code points (indices of the builder are characters, not UTF-16 units). */
export const sl = (s: string, a: number, b?: number) => Array.from(s).slice(a, b).join("");

export function buildRegex(sample: string, assignments: Assignment[], generalize: boolean): Built {
  const list = [...assignments].sort((a, b) => a.start - b.start);
  const notes: string[] = [];
  // the rightmost text group is the greedy one
  let lastText = -1;
  list.forEach((a, i) => {
    const text = sl(sample, a.start, a.end);
    if (!isNumeric(a, text)) lastText = i;
  });
  let out = "^";
  let pos = 0;
  list.forEach((a, i) => {
    out += literalToRegex(sl(sample, pos, a.start), generalize);
    const text = sl(sample, a.start, a.end);
    out += `(?P<${a.field}>${groupBody(a, text, i === lastText, notes)})`;
    pos = a.end;
  });
  out += literalToRegex(sl(sample, pos), generalize) + "$";
  return { regex: out, notes };
}

function isNumeric(a: Assignment, text: string): boolean {
  const k = fieldKind(a.field);
  return (k === "disc" || k === "track" || k === "year") && /^\d+$/.test(text);
}

function groupBody(a: Assignment, text: string, greedy: boolean, notes: string[]): string {
  const k = fieldKind(a.field);
  if (k === "disc" || k === "track" || k === "year") {
    if (/^\d+$/.test(text)) return k === "year" && text.length === 4 ? "\\d{4}" : "\\d+";
    notes.push(translate("builder.notANumber", { text, field: a.field }));
  }
  return greedy ? ".+" : ".+?";
}

/** Remove what overlaps [start, end) and any other use of the same field, then add the assignment. */
export function assign(list: Assignment[], a: Assignment): Assignment[] {
  return [...list.filter((x) => x.end <= a.start || x.start >= a.end).filter((x) => x.field !== a.field), a].sort((p, q) => p.start - q.start);
}

/** Run of same-class characters (digits / letters / other) around index i: double-click selection. */
export function tokenAt(str: string, i: number): [number, number] {
  const s = Array.from(str);
  const cls = (c: string) => (/\d/.test(c) ? 0 : /[\p{L}\p{M}]/u.test(c) ? 1 : 2);
  const k = cls(s[i]!);
  let a = i;
  let b = i + 1;
  while (a > 0 && cls(s[a - 1]!) === k) a--;
  while (b < s.length && cls(s[b]!) === k) b++;
  return [a, b];
}

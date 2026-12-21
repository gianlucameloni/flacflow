import type { AlbumCredit, CreditEdit } from "../api/artistCredits";

export interface Layout {
  names: string[];
  joins: string[];
}

export function compose(layout: Layout, international?: string[]) {
  return layout.names.map((name, i) => (i ? layout.joins[i - 1] : "") + (international?.[i]?.trim() || name)).join("");
}

/** Markers are only suggestions. Unselected separators stay inside the name. */
export function divide(parts: string[], marks: number[]): Layout {
  const names: string[] = [];
  const joins: string[] = [];
  let start = 0;
  parts.forEach((part, i) => {
    if (i % 2 && marks.includes(i)) {
      names.push(parts.slice(start, i).join("").trim());
      joins.push(part);
      start = i + 1;
    }
  });
  names.push(parts.slice(start).join("").trim());
  return { names, joins };
}

export const joinPresets = [", ", " & ", "; ", " × ", "、", " feat. "] as const;

export function spacedJoin(raw: string) {
  return joinPresets.find((join) => join.trim() === raw.trim()) ?? raw;
}

export function splitOn(text: string, separator: string): Layout {
  if (!separator) return { names: [text], joins: [] };
  const sections = text.split(separator);
  const names = sections.map((part) => part.trim());
  const joins = sections.slice(1).map((part, i) =>
    sections[i]!.slice(sections[i]!.trimEnd().length) + separator + part.slice(0, part.length - part.trimStart().length));
  return { names, joins };
}

export const normalizedName = (name: string) => name.trim().replace(/\s+/gu, " ").normalize("NFC").toLowerCase();
export const occurrence = (credit: CreditEdit, track: number) => JSON.stringify([track, credit.tag, credit.index, credit.original]);

export interface Occurrence {
  key: string;
  track: number;
  base: AlbumCredit;
  current: CreditEdit;
  edited: boolean;
}

export function occurrences(credits: AlbumCredit[], edits: CreditEdit[]): Occurrence[] {
  const byTrack = new Map(edits.flatMap((edit) => edit.track_ids.map((track) => [occurrence(edit, track), edit] as const)));
  return credits.flatMap((base) => base.track_ids.map((track) => {
    const key = occurrence(base, track);
    return { key, track, base, current: byTrack.get(key) ?? base, edited: byTrack.has(key) };
  }));
}

export function distinctCredits(rows: Occurrence[]) {
  const groups = new Map<string, Occurrence[]>();
  for (const row of rows) {
    const { current, base, edited } = row;
    const key = JSON.stringify([base.original, current.names, current.joins, current.international, !!current.replace_plural,
      edited, base.confirmed, base.ambiguous && row.key, base.plural, base.external_ids]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(row);
  }
  return [...groups.values()];
}

/** Keep exceptions disjoint and merge only exactly equivalent per-occurrence changes. */
export function updateCredits(rows: Occurrence[], changes: Map<string, Layout & Pick<CreditEdit, "international" | "replace_plural" | "variant_sources"> | null>): CreditEdit[] {
  const merged = new Map<string, CreditEdit>();
  for (const row of rows) {
    const value = changes.has(row.key) ? changes.get(row.key) : row.edited ? row.current : null;
    if (!value) continue;
    const { tag, original, index } = row.base;
    const { names, joins, international, replace_plural, variant_sources } = value;
    const payload = { tag, original, index, names, joins, international, ...(replace_plural && { replace_plural }), ...(variant_sources?.some(Boolean) && { variant_sources }) };
    const key = JSON.stringify(payload);
    if (!merged.has(key)) merged.set(key, { ...payload, track_ids: [] });
    merged.get(key)!.track_ids.push(row.track);
  }
  return [...merged.values()];
}

export const resolved = (row: Occurrence) => row.edited || row.base.confirmed || row.base.origin === "plural" || row.base.parts.length === 1;
export interface Person {
  key: string;
  name: string;
  value: string;
  positions: { row: Occurrence; index: number }[];
  ambiguous: boolean;
}

/** Never carry a variant to an unconfirmed split, repeated name or conflicting identity. */
export function people(rows: Occurrence[]): Person[] {
  const candidates = new Map<string, { row: Occurrence; index: number; external?: string }[]>();
  for (const row of rows) {
    if (!resolved(row)) continue;
    row.current.names.forEach((name, index) => {
      const key = normalizedName(name);
      const old = row.base.names.findIndex((previous) => normalizedName(previous) === key);
      if (!candidates.has(key)) candidates.set(key, []);
      candidates.get(key)!.push({ row, index, external: row.base.external_ids?.[old] });
    });
  }
  const result: Person[] = [];
  for (const [key, positions] of candidates) {
    const external = new Set(positions.map((entry) => entry.external).filter(Boolean));
    const values = new Set(positions.map(({ row, index }) => row.current.international[index]).filter(Boolean));
    const ambiguous = external.size > 1 || values.size > 1 || positions.some(({ row }) =>
      row.base.ambiguous || row.current.names.filter((name) => normalizedName(name) === key).length > 1);
    for (const group of ambiguous ? positions.map((entry) => [entry]) : [positions]) {
      const { row, index } = group[0]!;
      result.push({ key: ambiguous ? row.key + index : key, name: row.current.names[index]!,
        value: ambiguous ? row.current.international[index] ?? "" : [...values][0] ?? "", positions: group, ambiguous });
    }
  }
  return result;
}

export function confirmLayout(rows: Occurrence[], selected: Set<string>, layout: Layout, replace: boolean, preview?: string[]) {
  const known = preview ? new Map<string, string>() : knownVariants(rows);
  const changes = new Map<string, CreditEdit>();
  const keys = layout.names.map(normalizedName);
  for (const row of rows) {
    if (!selected.has(row.key)) continue;
    const old = row.current.names.map(normalizedName);
    const international = preview ?? layoutVariants(row, layout, known);
    const variant_sources = compose(layout) === compose(row.current) && keys.every((key, i) => key === old[i])
      ? row.current.variant_sources?.map((source, i) => international[i] === row.current.international[i] ? source : null) : undefined;
    changes.set(row.key, { ...row.current, ...layout, international, replace_plural: replace, variant_sources });
  }
  return updateCredits(rows, changes);
}

export function setVariant(rows: Occurrence[], person: Person, value: string, proposalFor?: (row: Occurrence) => string | undefined) {
  const changes = new Map<string, CreditEdit>();
  for (const { row, index } of person.positions) {
    const international = row.current.names.map((_, i) => i === index ? value : row.current.international[i] ?? "");
    const variant_sources = row.current.names.map((_, i) => i === index ? proposalFor?.(row) ?? null : row.current.variant_sources?.[i] ?? null);
    changes.set(row.key, { ...row.current, international, variant_sources });
  }
  return updateCredits(rows, changes);
}

export function effectiveVariant(row: Occurrence, index: number, offers: Map<string, string>) {
  const solo = !row.edited && row.current.names.length === 1 && row.base.original === row.current.names[index];
  return (solo && offers.get(row.base.tag + row.track)) || row.current.international[index] || "";
}

/** Only checked solo spellings can supply a name across credits. A whole
 * collaboration is never the spelling of one of its members. */
export function knownVariants(rows: Occurrence[], offers = new Map<string, string>()) {
  const known = new Map<string, string>();
  for (const person of people(rows)) {
    if (person.ambiguous) continue;
    const values = new Set(person.positions.map(({ row, index }) =>
      effectiveVariant(row, index, offers)));
    values.delete("");
    if (values.size === 1) known.set(person.key, [...values][0]!);
  }
  return known;
}

export function layoutVariants(row: Occurrence, layout: Layout, known: Map<string, string>) {
  const keys = layout.names.map(normalizedName);
  const old = row.current.names.map(normalizedName);
  return keys.map((key, index) => {
    if (row.base.ambiguous || keys.indexOf(key) !== keys.lastIndexOf(key) || old.indexOf(key) !== old.lastIndexOf(key)) {
      return old.length === keys.length && old.every((v, i) => v === keys[i]) ? row.current.international[index] ?? "" : "";
    }
    const previous = old.indexOf(key);
    if (previous >= 0 && (row.edited || row.current.international[previous])) return row.current.international[previous] ?? "";
    return known.get(key) ?? "";
  });
}

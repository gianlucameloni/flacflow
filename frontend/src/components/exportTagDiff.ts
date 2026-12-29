import type { Tags } from "../api/types";

export interface WrittenTag {
  key: string;
  values: string[];
  change: "same" | "added" | "changed";
  before?: string[];
}

const ORDER = ["TITLE", "ARTIST", "ARTISTS", "ALBUM", "ALBUMARTIST", "ALBUMARTISTS", "TRACKNUMBER", "TRACKTOTAL", "DISCNUMBER", "DISCTOTAL", "DATE", "GENRE"];
const rank = (key: string) => {
  const i = ORDER.indexOf(key.toUpperCase());
  return i < 0 ? ORDER.length : i;
};
const byRank = (a: string, b: string) => rank(a) - rank(b) || a.localeCompare(b);
const GAIN = /^(REPLAYGAIN_|R128_)/;

/** Tag names ignore case, and "1/13" in one field equals a number and its total in two. */
function comparable(tags: Tags) {
  const out = new Map<string, string[]>();
  for (const [key, values] of Object.entries(tags)) {
    const name = key.toUpperCase();
    out.set(name, [...(out.get(name) ?? []), ...values]);
  }
  for (const [number, total] of [["TRACKNUMBER", "TRACKTOTAL"], ["DISCNUMBER", "DISCTOTAL"]] as const) {
    const pair = /^\s*(\S+)\s*\/\s*(\d+)\s*$/.exec(out.get(number)?.[0] ?? "");
    if (!pair) continue;
    out.set(number, [pair[1]!]);
    if (!out.has(total)) out.set(total, [pair[2]!]);
  }
  return out;
}

const equal = (a: string[] | undefined, b: string[] | undefined) =>
  !!a && !!b && a.length === b.length && a.every((value, i) => value === b[i]);

/** Compare the tags planned for one output with those read from its source file. */
export function diffTags(source: Tags, written: Tags, gainPending = false) {
  const before = comparable(source);
  const after = comparable(written);
  const tags = Object.keys(written).sort(byRank).map((key): WrittenTag => {
    const name = key.toUpperCase();
    const old = before.get(name);
    if (equal(old, after.get(name))) return { key, values: written[key]!, change: "same" };
    return old ? { key, values: written[key]!, change: "changed", before: old } : { key, values: written[key]!, change: "added" };
  });
  // Gain values are measured during export, so the old ones are replaced rather than dropped.
  const dropped = [...before.keys()].filter(key => !after.has(key) && !(gainPending && GAIN.test(key))).sort(byRank)
    .map(key => ({ key, values: before.get(key)! }));
  return { tags, dropped, different: tags.filter(tag => tag.change !== "same").length };
}

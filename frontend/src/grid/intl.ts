import type { TrackRow } from "../api/types";
import { lookup } from "./tags";

/** The four tags that can have a sibling `<TAG>_INTL` with the international value (DESIGN 18.10). */
export const INTL_BASES = ["TITLE", "ALBUM", "ARTIST", "ALBUMARTIST"] as const;
export type IntlBase = (typeof INTL_BASES)[number];

// Han (and the extension blocks / compatibility ideographs), Hiragana, Katakana (incl. halfwidth), Hangul:
// the same ranges as backend core/scripts.py `has_cjk`
const CJK = /[ᄀ-ᇿ぀-ヿ㄰-㆏ㇰ-ㇿ㐀-䶿一-鿿가-힯豈-﫿ｦ-ﾟ]|[\u{20000}-\u{2fa1f}]/u;
export const hasCjk = (text: string): boolean => CJK.test(text);

/** Does the field of these tracks hold CJK text and no international value yet (a track with text but no `*_INTL`)? */
export function needsIntl(tracks: TrackRow[], base: IntlBase): boolean {
  return tracks.some((t) => (lookup(t.tags, base) ?? []).some(hasCjk) && !(lookup(t.tags, `${base}_INTL`) ?? []).some((v) => v.trim() !== ""));
}

/** The distinct international values of the field over the tracks (empty = none). */
export function intlValues(tracks: TrackRow[], base: IntlBase): string[] {
  const out = new Set<string>();
  for (const t of tracks) for (const v of lookup(t.tags, `${base}_INTL`) ?? []) if (v.trim()) out.add(v);
  return [...out];
}

/** Do the tracks carry any `*_INTL` value? */
export const hasAnyIntl = (tracks: TrackRow[]): boolean => INTL_BASES.some((b) => intlValues(tracks, b).length > 0);

/** The export format of a field with an international value, as backend `core/intl_compose.py`: the original alone when the two are the same. */
export function composeIntl(format: string, original: string, international: string): string {
  const a = original.normalize("NFC").trim();
  const b = international.normalize("NFC").trim();
  if (!b || a.toLowerCase() === b.toLowerCase()) return original;
  return format.replace("{original}", original).replace("{international}", international.trim());
}

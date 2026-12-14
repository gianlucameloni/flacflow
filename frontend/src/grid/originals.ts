import { DESTINATIONS, destLabel, type ExportProfile, type TrackRow } from "../api/types";
import { INTL_BASES } from "./intl";
import { lookup, formatValues } from "./tags";

export function projectedOriginal(track: TrackRow, base: string): string {
  const values = lookup(track.tags, base);
  const intl = lookup(track.tags, base + "_INTL");
  const normalize = (s: string) => s.normalize("NFC").trim().toLowerCase();
  return values?.some((v, i) => intl?.[i]?.trim() && normalize(v) !== normalize(intl[i]!))
    ? formatValues(values) : "";
}

// Profile-generated backups are projections, never editable workspace fields.
export function originalColumns(profile: ExportProfile | undefined, tracks: TrackRow[]) {
  if (!profile) return [];
  const dests = DESTINATIONS.filter(d => profile[d]?.enabled &&
    ["intl_keep", "intl_both", "off_both", "compose_both"].includes(profile[d].intl_titles ?? ""));
  if (!dests.length) return [];
  const destinations = dests.map(d => destLabel(d, undefined, profile.opus)).join(", ");
  return INTL_BASES.filter(base => tracks.some(row => projectedOriginal(row, base))).map(base => ({
    id: "preview:" + base + "_ORIGINAL", base, destinations, profile: profile.name,
  }));
}
export type OriginalColumns = ReturnType<typeof originalColumns>;

import { Check, X } from "lucide-react";
import type { IntlCandidate, IntlEdit, IntlField, IntlRelease } from "../api/types";
import { hasCjk } from "../grid/intl";
import { translate, useT } from "../i18n";
import { Badge } from "./ui/Badge";

/** Pieces shared by the international titles review panel and the inline lookup of the Suggestions row (DESIGN 18.10). */

export const SOURCE_NAME = { itunes: "iTunes", discogs: "Discogs", musicbrainz: "MusicBrainz" } as const;

/** «iTunes · official title»: the source and the kind of a candidate are always visible. */
const CHIPS = {
  itunes_official: "intlReview.chip.itunes_official",
  discogs_translation: "intlReview.chip.discogs_translation",
  musicbrainz_alias: "intlReview.chip.musicbrainz_alias",
  musicbrainz_transliteration: "intlReview.chip.musicbrainz_transliteration",
} as const;

export function chipText(c: IntlCandidate): string {
  const key = CHIPS[`${c.source}_${c.kind}` as keyof typeof CHIPS];
  return key ? translate(key) : translate("intlReview.chip.other", { source: SOURCE_NAME[c.source] ?? c.source, kind: c.kind });
}

export function SourceChip({ c }: { c: IntlCandidate }) {
  // a transliteration is a weaker kind of answer: dashed, neutral chip instead of the blue one
  return c.kind === "transliteration" ? (
    <Badge className="border border-dashed border-zinc-400 italic" data-testid="intl-chip" data-kind={c.kind} data-source={c.source}>
      {chipText(c)}
    </Badge>
  ) : (
    <Badge tone="info" data-testid="intl-chip" data-kind={c.kind} data-source={c.source}>
      {chipText(c)}
    </Badge>
  );
}

export interface RowState {
  checked: boolean;
  value: string;
}

export const rowKey = (f: IntlField) => `${f.tag}|${f.current}|${f.track_ids.join(",")}`;

/** What a row starts as: the existing international value (unchecked), else the recommendation (checked), else nothing. */
export function initial(f: IntlField): RowState {
  if (f.existing) return { checked: false, value: f.existing };
  const rec = f.recommended !== null ? f.candidates[f.recommended] : undefined;
  return rec ? { checked: true, value: rec.value } : { checked: false, value: "" };
}

/** A value already in Latin script has nothing to translate: not listed (unless it has a stored international value). */
export const listedFields = (fields: IntlField[] | undefined): IntlField[] | undefined => fields?.filter((f) => hasCjk(f.current) || !!f.existing);

/** The edit that stores `value` for a field (the artist rows keep their original so the export can pair them). */
export function toEdit(f: IntlField, value: string): IntlEdit {
  const v = value.trim();
  const cand = f.candidates.find((c) => c.value === v);
  const e: IntlEdit = { tag: f.tag, track_ids: f.track_ids, value: v };
  if (f.tag === "ARTIST" || f.tag === "ALBUMARTIST") e.original = f.current;
  if (cand) e.source = cand.source;
  return e;
}

/** What the review panel preselects: the recommended (full confidence) values of the listed fields, never an existing one. */
export function recommendedRows(fields: IntlField[] | undefined): { field: IntlField; candidate: IntlCandidate; edit: IntlEdit }[] {
  const out: { field: IntlField; candidate: IntlCandidate; edit: IntlEdit }[] = [];
  for (const f of listedFields(fields) ?? []) {
    const s = initial(f);
    if (!s.checked || s.value.trim() === "" || s.value.trim() === (f.existing ?? "")) continue;
    const candidate = f.recommended !== null ? f.candidates[f.recommended] : undefined;
    if (candidate) out.push({ field: f, candidate, edit: toEdit(f, s.value) });
  }
  return out;
}

/** The matched release: source, title, artist · year · tracks and the two confidence checks (date, track count). */
export function ReleaseSummary({ chosen, trackCount }: { chosen: IntlRelease | undefined; trackCount: number }) {
  const t = useT();
  if (!chosen) return <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("intlReview.noRelease")}</p>;
  const tracksOk = chosen.tracks !== null && chosen.tracks === trackCount;
  const dateOk = chosen.confidence === "full" || !tracksOk;
  const mark = (ok: boolean, label: string) => (
    <span className={ok ? "text-green-700 dark:text-green-400" : "text-amber-700 dark:text-amber-400"} data-ok={ok ? "1" : "0"}>
      {ok ? <Check size={12} className="inline" aria-hidden /> : <X size={12} className="inline" aria-hidden />} {label}
    </span>
  );
  return (
    <div className="space-y-1" data-testid="intl-release">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="info">{SOURCE_NAME[chosen.source]}</Badge>
        <span className="font-medium">{chosen.title}</span>
      </div>
      <div className="text-xs text-zinc-600 dark:text-zinc-300">
        {[chosen.artist, chosen.date.slice(0, 4), chosen.tracks !== null ? t("count.track", { n: chosen.tracks }) : ""].filter(Boolean).join(" · ")}
      </div>
      <div className="flex gap-3 text-xs" data-testid="intl-confidence">
        {mark(dateOk, t("intlReview.dateMatches"))}
        {mark(tracksOk, t("intlReview.tracksMatch"))}
      </div>
    </div>
  );
}

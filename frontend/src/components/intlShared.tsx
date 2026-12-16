import { Check, X } from "lucide-react";
import type { IntlCandidate, IntlEdit, IntlField, IntlRelease, IntlTitles } from "../api/types";
import { hasCjk } from "../grid/intl";
import { hasKey, translate, useT } from "../i18n";
import { Badge } from "./ui/Badge";

/** Pieces shared by the international titles review panel and the inline lookup of the Suggestions row (DESIGN 18.10). */

export const SOURCE_NAME = { musicbrainz: "MusicBrainz", discogs: "Discogs", itunes: "iTunes" } as const;

export function reasonText(reason: string) {
  const key = `matchReason.${reason}`;
  return hasKey(key) ? translate(key) : reason;
}

export function MatchReasons({ reasons }: { reasons?: string[] }) {
  const t = useT();
  if (!reasons?.length) return null;
  return <details className="text-xs text-zinc-600 dark:text-zinc-400">
    <summary className="cursor-pointer">{t("metadata.details")} ({reasons.length})</summary>
    {reasons.map(reasonText).join(" · ")}
  </details>;
}

export function titleSources(sources: IntlTitles["sources"] | undefined): string {
  return [
    SOURCE_NAME.musicbrainz,
    ...(sources?.discogs === "ok" ? [SOURCE_NAME.discogs] : []),
    ...(sources?.itunes === "ok" ? [SOURCE_NAME.itunes] : []),
  ].join(", ");
}

/** «MusicBrainz · official title»: the source and the kind of a candidate are always visible. */
const CHIPS = {
  musicbrainz_official: "intlReview.chip.musicbrainz_official",
  itunes_official: "intlReview.chip.itunes_store",
  itunes_translation: "intlReview.chip.itunes_store",
  discogs_translation: "intlReview.chip.discogs_translation",
  musicbrainz_pseudo_release: "intlReview.chip.musicbrainz_pseudo_release",
  musicbrainz_alias: "intlReview.chip.musicbrainz_alias",
  musicbrainz_transliteration: "intlReview.chip.musicbrainz_transliteration",
  musicbrainz_sort_name: "intlReview.chip.musicbrainz_sort_name",
} as const;

export function chipText(c: IntlCandidate): string {
  return [sourceText(c), c.market, c.language, c.script, c.style_only ? translate("metadata.style") : ""].filter(Boolean).join(" · ");
}

function sourceText(c: IntlCandidate): string {
  if (c.romanized) {
    return translate(c.kind === "official" ? "intlReview.chip.romanized_official" : "intlReview.chip.romanized_community");
  }
  const key = CHIPS[`${c.source}_${c.kind}` as keyof typeof CHIPS];
  return key ? translate(key) : translate("intlReview.chip.other", { source: SOURCE_NAME[c.source] ?? c.source, kind: c.kind });
}

export function SourceChip({ c }: { c: IntlCandidate }) {
  return c.romanized || c.kind === "transliteration" || c.kind === "sort_name" ? (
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
  candidate?: IntlCandidate;
  checked: boolean;
  value: string;
}

export const rowKey = (f: IntlField) => `${f.tag}|${f.current}|${f.track_ids.join(",")}`;

export function recommendation(f: IntlField): IntlCandidate | undefined {
  if (f.ambiguous) return undefined;
  const candidate = f.recommended !== null ? f.candidates[f.recommended] : undefined;
  return candidate?.confidence === "full" && !candidate.style_only ? candidate : undefined;
}

/**
 * What a row starts as: the recommendation (checked), else the existing international value (unchecked), else nothing.
 * A stored value is only kept over the recommendation when the recommendation is an automatic one: the release the
 * user picked is confirmed, so its value is preselected even where another one is stored.
 */
export function initial(f: IntlField): RowState {
  const rec = recommendation(f);
  if (f.existing && !(rec?.chosen && rec.value.trim() !== f.existing)) return { checked: false, value: f.existing };
  return rec ? { checked: true, value: rec.value, candidate: rec } : { checked: false, value: "" };
}

/** A value already in Latin script has nothing to translate: not listed (unless it has a stored international value). */
export const listedFields = (fields: IntlField[] | undefined): IntlField[] | undefined => fields?.filter((f) => hasCjk(f.current) || !!f.existing || f.candidates.some((c) => c.style_only));

/** The edit that stores `value` for a field (the artist rows keep their original so the export can pair them). */
export function toEdit(f: IntlField, value: string, selected?: IntlCandidate): IntlEdit {
  const v = value.trim();
  const cand = selected ?? f.candidates.find((c) => c.value === v);
  const e: IntlEdit = { tag: f.tag, track_ids: f.track_ids, value: v };
  if (f.tag === "ARTIST" || f.tag === "ALBUMARTIST") e.original = f.current;
  if (cand) {
    e.source = cand.source;
    const { market, language, script, status, track_ref, track_date, collection_date, subject, kind, release } = cand;
    if (release || market || subject || status) e.evidence = { market, language, script, status, track_ref, track_date, collection_date, subject, kind, release };
  }
  return e;
}

/** What the review panel preselects: the recommended (full confidence) values of the listed fields, never one already stored. */
export function recommendedRows(fields: IntlField[] | undefined): { field: IntlField; candidate: IntlCandidate; edit: IntlEdit }[] {
  const out: { field: IntlField; candidate: IntlCandidate; edit: IntlEdit }[] = [];
  for (const f of listedFields(fields) ?? []) {
    const s = initial(f);
    if (!s.checked || s.value.trim() === "" || s.value.trim() === (f.existing ?? "")) continue;
    const candidate = recommendation(f);
    if (candidate) out.push({ field: f, candidate, edit: toEdit(f, s.value, candidate) });
  }
  return out;
}

const FORMAT_KEYS = ["cd", "vinyl", "digital", "cassette", "sacd", "dvd", "bluray"] as const;

export function releaseFormats(r: IntlRelease): string {
  return r.formats.map((f) => {
    const name = (FORMAT_KEYS as readonly string[]).includes(f.name) ? translate(`intlReview.format.${f.name}` as "intlReview.format.cd") : f.name;
    return f.qty > 1 ? `${f.qty}×${name}` : name;
  }).join(" + ");
}

/** The facts that tell two editions apart: country, media, label + catalogue number, barcode / Discogs id. */
export function releaseFacts(r: IntlRelease): string[] {
  return [
    r.store ?? r.country ?? "",
    releaseFormats(r),
    [r.label, r.catno].filter(Boolean).join(" "),
    r.discogs_id ? translate("intlReview.discogsId", { id: r.discogs_id }) : "",
    r.barcode ? translate("intlReview.barcode", { code: r.barcode }) : "",
  ].filter(Boolean);
}

/** Coverage of the international names offered by the release. */
export function providesText(r: IntlRelease): string {
  const p = r.provides;
  if (!p) return "";
  const mark = (ok: boolean) => (ok ? "✓" : "✗");
  const params = { album: mark(p.album), artist: mark(p.artist), n: p.tracks ?? 0, total: p.tracks_total };
  return translate(p.tracks === null ? "intlReview.providesUnknown" : "intlReview.provides", params);
}

/** The label of a release in a select: «Discogs · title — artist (year) · 13 tracks · facts · provides · low confidence». */
export function releaseLabel(r: IntlRelease, withSource: boolean): string {
  const head = `${withSource ? `${SOURCE_NAME[r.source]} · ` : ""}${r.title} — ${r.artist}${r.date ? ` (${r.date.slice(0, 4)})` : ""}`;
  return [
    head,
    r.tracks !== null ? translate("count.track", { n: r.tracks }) : "",
    ...releaseFacts(r),
    providesText(r),
    r.confidence === "low" ? translate("intlReview.low") : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The matched release, available international names, and the evidence used to identify it. */
export function ReleaseSummary({ chosen, trackCount, compact }: { chosen: IntlRelease | undefined; trackCount: number; compact?: boolean }) {
  const t = useT();
  if (!chosen) return <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("intlReview.noRelease")}</p>;
  const tracksOk = chosen.tracks !== null && chosen.tracks === trackCount;
  const mark = (ok: boolean, label: string) => (
    <span className={ok ? "text-green-700 dark:text-green-400" : "text-amber-700 dark:text-amber-400"} data-ok={ok ? "1" : "0"}>
      {ok ? <Check size={12} className="inline" aria-hidden /> : <X size={12} className="inline" aria-hidden />} {label}
    </span>
  );
  const heading = (
    <div className="flex flex-wrap items-center gap-2">
      <Badge tone="info">{SOURCE_NAME[chosen.source]}</Badge>
      <span className={compact ? "text-base font-semibold [overflow-wrap:anywhere]" : "font-medium"}>{chosen.title}</span>
    </div>
  );
  const facts = (
    <div className="text-xs text-zinc-600 [overflow-wrap:anywhere] dark:text-zinc-300">
      {[chosen.artist, chosen.date.slice(0, 4), chosen.tracks !== null ? t("count.track", { n: chosen.tracks }) : "", ...releaseFacts(chosen)].filter(Boolean).join(" · ")}
    </div>
  );
  const coverage = chosen.provides && (
    <div className="text-xs text-zinc-600 dark:text-zinc-300" data-testid="intl-provides">
      {providesText(chosen)}
    </div>
  );
  const evidence = (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs" data-testid="intl-confidence">
      {chosen.date_checked ? (
        mark(chosen.date_matches, t(compact ? chosen.date_matches ? "intlReview.dateAgrees" : "intlReview.dateDiffers" : "intlReview.dateMatches"))
      ) : (
        <span className="text-zinc-500 dark:text-zinc-400" data-ok="n/a" data-testid="intl-date-unchecked">
          {t("intlReview.dateNotChecked")}
        </span>
      )}
      {chosen.tracks === null || !trackCount ? (
        <span className="text-zinc-600 dark:text-zinc-400" data-ok="n/a">{t("intlReview.trackCountUnknown")}</span>
      ) : mark(tracksOk, t(compact ? tracksOk ? "intlReview.trackCountAgrees" : "intlReview.trackCountDiffers" : "intlReview.tracksMatch"))}
      <MatchReasons reasons={chosen.reasons} />
      {chosen.aligned_tracks != null && <span>{t("metadata.verified", { aligned: chosen.aligned_tracks, verified: chosen.verified_tracks ?? 0 })}</span>}
      {chosen.tracklist_matches !== undefined && mark(chosen.tracklist_matches, t(compact ? chosen.tracklist_matches ? "intlReview.tracklistAgrees" : "intlReview.tracklistDiffers" : "intlReview.tracklistMatches"))}
    </div>
  );
  return (
    <div className="space-y-1" data-testid="intl-release">
      {compact ? (
        <>
          <div className="flex min-h-7.5 flex-wrap items-center gap-x-3 gap-y-1">{heading}{facts}</div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {chosen.confidence === "low" && <strong className="text-sm text-amber-800 dark:text-amber-300">{t("intlReview.checkRelease")}</strong>}
            {evidence}
            {coverage}
          </div>
        </>
      ) : <>{heading}{facts}{coverage}{evidence}</>}
    </div>
  );
}

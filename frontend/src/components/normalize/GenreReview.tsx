import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import type { AlbumContext, Decision, GenreItem, GenreProvider, GenreSelection, RuleMode } from "../../api/normalization";
import type { IntlRelease } from "../../api/types";
import { releaseLabel } from "../intlShared";
import type { Choices, Proposal } from "./decisions";
import { lookup } from "../../grid/tags";
import { usePersistentState } from "../../hooks/usePersistentState";
import { useT } from "../../i18n";
import { Button } from "../ui/Button";

const providers = { musicbrainz: "MusicBrainz", discogs: "Discogs", lastfm: "Last.fm" } as const;
const providerKeys = Object.keys(providers) as GenreProvider[];
const key = (v: string) => v.normalize("NFKC").toLowerCase().replace(/[\s\p{Dash_Punctuation}]+/gu, "");
const defaults = { musicbrainz: true, discogs: true, library: true, detail: "specific", limit: 3 };

function GenreLabel({ item }: { item: GenreItem }) {
  const t = useT();
  return <span className="min-w-0 wrap-anywhere"><strong>{item.value}</strong>{" · "}
    {item.sources.map(s => t(`genres.${s}`)).join(", ")}{item.library && " · " + t("genres.spelling")}
  </span>;
}

export function GenreReview({ id, ctx, includeRules, selection, change, disabled }: {
  id: number; ctx: AlbumContext; includeRules: RuleMode; selection?: GenreSelection;
  change: (next?: GenreSelection) => void; disabled: boolean;
}) {
  const t = useT();
  const [prefs, save] = usePersistentState("flacflow.genreReview", defaults);
  const [lastfm, setLastfm] = useState(false);
  const [manual, setManual] = useState("");
  const [more, setMore] = useState(false);

  const [artist, title] = ctx.genre_subject ?? [];
  const selected = selection?.items ?? [];
  const enabled = providerKeys.filter(p => p === "lastfm" ? lastfm : prefs[p]);
  const lookupGenres = useMutation({
    mutationFn: () => api.genreSearch(id, ctx.review_revision, includeRules, enabled, prefs.library),
    retry: false,
  });
  const result = lookupGenres.data;
  const values = Object.values(ctx.tags).map(row => lookup(row, "GENRE") ?? []);
  const current = [...new Set(values.flat())];
  const mixed = new Set(values.map(v => JSON.stringify(v))).size > 1;
  const candidates = result?.items.filter(item => !selected.some(s => key(s.value) === key(item.value))) ?? [];
  const specific = result?.items.some(i => !i.broad);
  const shown = more ? candidates : candidates.filter(i => prefs.detail === "both" ||
    (prefs.detail === "broad" ? i.broad : !specific || !i.broad)).slice(0, prefs.limit);
  const setItems = (items: GenreItem[]) => change(items.length ? { mode: selection?.mode ?? "add", items } : undefined);
  const ready = !!manual.trim() && !selected.some(i => key(i.value) === key(manual)) && selected.length < 20;
  return <fieldset disabled={disabled} className="norm-card min-w-0 space-y-3 wrap-anywhere" data-testid="genre-review">
    <legend className="font-semibold">{t("genres.title")}</legend>
    <p>{t("genres.current")} · {current.join(" · ") || "—"} {mixed && t("genres.mixed")}</p>
    <p>{t("genres.independent")}</p>
    {ctx.schema.required.includes("GENRE") && values.some(row => !row.length) && <p className="norm-required">{t("norm.required")}</p>}
    <div className="flex flex-wrap gap-3">
      {providerKeys.map(p => <label key={p}>
        <input type="checkbox" checked={enabled.includes(p)} disabled={lookupGenres.isPending}
          onChange={e => {
            if (p === "lastfm") setLastfm(e.target.checked);
            else save({ ...prefs, [p]: e.target.checked });
            lookupGenres.reset();
          }} /> {providers[p]}
      </label>)}
    </div>
    <details>
      <summary className="cursor-pointer">{t("genres.preferences")}</summary>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <label>{t("genres.detail")} <select className="select" value={prefs.detail}
          onChange={e => { setMore(false); save({ ...prefs, detail: e.target.value }); }}>
          {(["specific","broad","both"] as const).map(d => <option key={d} value={d}>{t(`genres.${d}`)}</option>)}
        </select></label>
        <label>{t("genres.limit")} <select className="select" value={prefs.limit}
          onChange={e => { setMore(false); save({ ...prefs, limit: Number(e.target.value) }); }}>
          {[1,2,3,5,10].map(n => <option key={n}>{n}</option>)}
        </select></label>
        <label><input type="checkbox" checked={prefs.library} disabled={lookupGenres.isPending}
          onChange={e => { save({ ...prefs, library: e.target.checked }); lookupGenres.reset(); }} /> {t("genres.library")}</label>
      </div>
      <p className="mt-2 text-sm">{t("genres.saved")}</p>
    </details>
    <p className="text-sm">{artist && title ? t("genres.sent", { artist, title }) : t("genres.missing")}</p>
    <Button size="sm" data-testid="genre-search" disabled={!artist || !title || !enabled.length || lookupGenres.isPending}
      onClick={() => { setMore(false); lookupGenres.mutate(); }}>{t(lookupGenres.isPending ? "genres.loading" : "genres.search")}</Button>
    <div role="status" className="text-sm">
      {lookupGenres.isError && t("genres.error")}
      {result && providerKeys.map(p => {
        const status = result.status[p];
        return status && <p key={p}>{providers[p]} · {t(`genres.${status}`)}</p>;
      })}
    </div>
    <div className="space-y-2">
      {selected.map(item => <label key={item.value} className="flex items-start gap-2">
        <input type="checkbox" checked onChange={() => setItems(selected.filter(s => s !== item))} />
        <GenreLabel item={item} />
      </label>)}
      {shown.map(({value, sources, library}) => <label key={value} className="flex items-start gap-2">
        <input type="checkbox" checked={false} disabled={selected.length >= 20}
          onChange={() => setItems([...selected, {value, sources, library}])} />
        <GenreLabel item={{value, sources, library}} />
      </label>)}
      {shown.length < candidates.length && <Button size="sm" variant="ghost" onClick={() => setMore(true)}>{t("genres.more")}</Button>}
    </div>
    <div className="flex flex-wrap gap-2">
      <input className="input min-w-0" maxLength={100} aria-label={t("genres.manual")} placeholder={t("genres.manual")}
        value={manual} onChange={e => setManual(e.target.value)} />
      <Button size="sm" disabled={!ready} onClick={() => {
        setItems([...selected, { value: manual.trim(), sources: ["manual"], library: false }]); setManual("");
      }}>{t("genres.include")}</Button>
    </div>
    {selection && <div className="flex flex-wrap items-center gap-3">
      {(["add", "replace"] as const).map(value => <label key={value}>
        <input type="radio" name="genre-mode" checked={selection.mode === value}
          onChange={() => { change({ ...selection, mode: value }); }} /> {t(`genres.${value}`)}
      </label>)}
      <Button size="sm" onClick={() => change()}>{t("genres.clear")}</Button>
    </div>}
  </fieldset>;
}

export function ReviewSources({ body, reference, release, summary, proposals, choices, provider }: {
  body: Decision; reference: string; release?: IntlRelease; summary: boolean;
  proposals: Proposal[]; choices: Choices; provider?: string | null;
}) {
  const t = useT();
  const names = new Set(body.intl_edits.map(e => "source" in e && e.source ?
    [e.source, e.evidence?.market, e.evidence?.language, e.evidence?.release].filter(Boolean).join(" · ") : t("norm.manual")));
  const fields = new Map<string, Set<string>>();
  function add(tag: string, origin: string) {
    const group = fields.get(origin) ?? new Set<string>();
    group.add(tag);
    fields.set(origin, group);
  }
  for (const edit of body.local_edits) {
    const row = proposals.find(p => p.tag === edit.tag && p.ids.join() === edit.track_ids.join());
    const fromTitle = row?.fromTitle && !choices[row.key]?.manual;
    add(edit.tag, fromTitle ? t("norm.fromTitle") : edit.source === "alias" && row?.alias ? row.alias : t(`genres.${edit.source}`));
  }
  for (const edit of body.edits) add(edit.tag, edit.release ?? edit.source ?? reference);
  for (const edit of body.credit_edits ?? []) add(edit.tag, t("genres.credits"));
  return <div className="space-y-1 text-sm wrap-anywhere" data-testid="review-sources">
    <p><strong>{t("genres.reference")}</strong> · {reference === "none" ? t("genres.local") : release ? releaseLabel(release, true) : reference}</p>
    {names.size > 0 && <p>{t("genres.variants")} · {[...names].join(", ")}</p>}
    {summary && <>
      {body.include_rules && <p>{t("genres.rules")} {provider}</p>}
      {fields.size > 0 && <details>
        <summary className="cursor-pointer">{t("genres.byField")}</summary>
        {[...fields].map(([origin, tags]) => <p key={origin}><strong>{[...tags].join(", ")}</strong> · {origin}</p>)}
      </details>}
      {body.split_edition && <p><strong>{t("norm.splitEdition")}</strong> · {t("norm.splitValues", body.split_edition)}</p>}
      {body.genres && <div><strong>{t("genres.title")} · {t(`genres.${body.genres.mode}`)}</strong>
        {body.genres.items.map(item => <p key={item.value}><GenreLabel item={item} /></p>)}</div>}
      <p>{t("metadata.art")} · {body.cover?.provider ?? t("genres.unchanged")}</p>
    </>}
  </div>;
}

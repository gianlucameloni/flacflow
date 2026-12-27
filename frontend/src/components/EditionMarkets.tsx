import { hashKey, useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Pencil, X } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { GeneralSettings, IntlRelease, ReleaseSource } from "../api/types";
import { useLang, useT } from "../i18n";
import { useGeneral } from "./SettingsShell";
import { Button } from "./ui/Button";

type Config = GeneralSettings["edition_markets"];
const sources = ["musicbrainz", "discogs", "itunes"] as const;
// i18n-ignore (service names)
const names = { musicbrainz: "MusicBrainz", discogs: "Discogs", itunes: "iTunes" };
const supported = (code: string, source: string) => source !== "itunes" || !["XE", "XW"].includes(code);

function order(config: Config, source: ReleaseSource) {
  return (config[source] ?? config.global ?? []).filter(code => supported(code, source));
}

function priorityLabel(code: string, index: number) {
  return `${index + 1}. ${code}`;
}

function MarketOrder({ codes, countries }: { codes: string[]; countries?: GeneralSettings["edition_countries"] }) {
  const t = useT();
  if (!codes.length) return <span>{t("markets.default")}</span>;
  return <ol className={countries ? "flex flex-wrap gap-1" : "flex flex-wrap gap-x-3 gap-y-1"}>
    {codes.map((code, index) => <li key={code} title={countries?.[code]}
      className={countries
        ? "whitespace-nowrap rounded-control border border-current/15 bg-(--surface-raised) px-2 py-0.5 font-mono text-xs"
        : "whitespace-nowrap tabular-nums"}>
      {priorityLabel(code, index)}
    </li>)}
  </ol>;
}

export function MarketEditor({ settings, value, change }: {
  settings: GeneralSettings; value: Config; change: (next: Config) => void;
}) {
  const t = useT();
  const lang = useLang();
  const regions = new Intl.DisplayNames(lang, { type: "region" });
  const label = (code: string) => code === "XE" ? t("markets.europe") : code === "XW" ? t("markets.world") : regions.of(code) ?? code;
  const [drag, setDrag] = useState<{ key: string; index: number }>();
  function row(key: ReleaseSource | "global") {
    const title = key === "global" ? t("markets.global") : names[key];
    const codes = value[key] ?? [];
    const inherited = key !== "global" && value[key] === undefined;
    function update(next: string[]) {
      change({ ...value, [key]: next });
    }
    function move(index: number, to: number) {
      const next = [...codes];
      next.splice(to, 0, ...next.splice(index, 1));
      update(next);
    }
    return <div key={key} className="space-y-2" data-testid={`markets-${key}`}>
      <div className="flex flex-wrap items-center gap-3">
        <strong>{title}</strong>
        {key !== "global" && <label className="flex items-center gap-2">
          <input type="checkbox" checked={inherited} onChange={event => {
            if (!event.target.checked) update(order(value, key));
            else {
              const next = { ...value };
              delete next[key];
              change(next);
            }
          }}/>{t("markets.inherit")}
        </label>}
        {inherited && <MarketOrder codes={order(value, key)} />}
      </div>
      {!inherited && <div className="flex flex-wrap items-center gap-2">
        {!codes.length && <span>{t("markets.default")}</span>}
        {codes.map((code, index) => <div key={code} className="flex items-center gap-1 rounded-chip border px-2 py-1" draggable
          onDragStart={event => { event.dataTransfer.setData("text/plain", code); setDrag({ key, index }); }}
          onDragEnd={() => setDrag(undefined)}
          onDragOver={event => { if (drag?.key === key) event.preventDefault(); }}
          onDrop={event => { event.preventDefault(); if (drag?.key === key) move(drag.index, index); setDrag(undefined); }}>
          <span className="cursor-grab whitespace-nowrap tabular-nums" title={label(code)}>{priorityLabel(code, index)}</span>
          <button type="button" disabled={!index} aria-label={t("markets.up") + " " + code} onClick={() => move(index, index - 1)}><ArrowUp size={16}/></button>
          <button type="button" disabled={index === codes.length - 1} aria-label={t("markets.down") + " " + code} onClick={() => move(index, index + 1)}><ArrowDown size={16}/></button>
          <button type="button" aria-label={t("markets.remove") + " " + code} onClick={() => update(codes.filter(c => c !== code))}><X size={16}/></button>
        </div>)}
        {codes.length < 6 && <select className="select max-w-full" value="" aria-label={title + " · " + t("markets.add")}
          onChange={event => update([...codes, event.target.value])}>
          <option value="" disabled>{t("markets.add")}</option>
          {Object.keys(settings.edition_countries).filter(c => !codes.includes(c) && supported(c, key))
            .sort((a,b) => label(a).localeCompare(label(b), lang))
            .map(c => <option key={c} value={c}>{label(c)} ({c})</option>)}
        </select>}
      </div>}
    </div>;
  }
  return <section className="card space-y-3 p-4 text-sm">
    <h3 className="font-semibold">{t("markets.title")}</h3>
    <p>{t("markets.help")}</p>
    <label className="flex items-center gap-2">
      <input type="checkbox" data-testid="markets-strict" checked={!!value.strict}
        onChange={event => change({ ...value, strict: event.target.checked })} />
      {t("markets.strict")}
    </label>
    <p className="text-xs opacity-80">{t("markets.strictHelp")}</p>
    {row("global")}
    <details className="space-y-3" open={sources.some(s => value[s] !== undefined)}>
      <summary className="cursor-pointer">{t("markets.providers")}</summary>
      {sources.map(row)}
    </details>
    <p className="text-xs opacity-80">{t("markets.scope")}</p>
  </section>;
}

export function useEditionMarkets(items: IntlRelease[] = [], selected?: string | null, {
  covers = false, applied, resultsAt, busy = false,
}: { covers?: boolean; applied?: Config; resultsAt?: number; busy?: boolean } = {}) {
  const t = useT();
  const { data } = useGeneral();
  const client = useQueryClient();
  const [draft, setDraft] = useState<Config>();
  const [all, setAll] = useState(false);
  const save = useMutation({
    mutationFn: (edition_markets: Config) => api.putGeneralSettings({ edition_markets }),
    onSuccess: settings => {
      client.setQueryData(["general-settings"], settings);
      setDraft(undefined);
    },
  });
  const config = data?.edition_markets ?? {};
  const changed = applied !== undefined
    ? !!data && hashKey([applied]) !== hashKey([config])
    : save.isSuccess && !!resultsAt && save.submittedAt > resultsAt;
  // Until the next search, preserve the order and filtering of the previous result.
  const filters = applied ?? config;
  const summary: { name: string; codes: string[] }[] = [];
  const ranks = new Map<IntlRelease, number>();
  const preferred = new Set<IntlRelease>();
  const excluded = new Set<IntlRelease>();
  const aliases: Record<string, string> = { USA: "US", "UNITED STATES": "US", "UNITED KINGDOM": "GB", WORLD: "XW" };
  for (const source of sources) {
    if (covers && source === "discogs") continue;
    const current = order(config, source);
    if (current.length) summary.push({ name: names[source], codes: current });
    const codes = order(filters, source);
    const group = items.filter(r => r.source === source);
    const configured = (filters[source] ?? filters.global ?? []).length > 0;
    for (const r of group) {
      const places = (r.store || r.country || "").split(/[,/&]/).map(s => s.trim().toUpperCase());
      const rank = codes.findIndex(code => places.some(place =>
        (aliases[place] ?? place) === code || data?.edition_countries[code]?.toUpperCase() === place));
      if (rank >= 0) ranks.set(r, rank);
      else if (filters.strict && configured) excluded.add(r);
    }
    const first = codes.findIndex((_, i) => group.some(r => ranks.get(r) === i && r.tracklist_matches !== false &&
      (r.confidence === "full" || r.reasons?.includes("ambiguous_edition") && !r.reasons.some(reason => reason.endsWith("_conflict")))));
    for (const r of group) {
      if (!configured || filters.strict || (first < 0 ? ranks.has(r) : ranks.get(r) === first) ||
          r.id === selected || r.reasons?.includes("barcode_match")) preferred.add(r);
    }
  }
  // Keep the original match order for editions with the same market priority.
  const allowed = items.filter(r => !excluded.has(r))
    .sort((a, b) => (ranks.get(a) ?? Infinity) - (ranks.get(b) ?? Infinity));
  const visible = ranks.size ? allowed.filter(r => preferred.has(r)) : allowed;
  const edit = () => { save.reset(); setDraft(config); };
  const editor = (
    data && draft && <fieldset disabled={save.isPending} className="min-w-0 space-y-2">
      <MarketEditor settings={data} value={draft} change={setDraft}/>
      {save.error && <p role="alert">{save.error.message}</p>}
      <Button onClick={() => save.mutate(draft)}>{t("common.save")}</Button>
      <Button variant="ghost" onClick={() => setDraft(undefined)}>{t("common.cancel")}</Button>
    </fieldset>
  );
  const preferences = editor || (data?.edition_countries && <div className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <strong>{t("markets.title")}</strong>
      <Button icon={Pencil} disabled={busy} onClick={edit}>{t("markets.edit")}</Button>
    </div>
    {!!summary.length && <div className="space-y-2" data-testid="edition-market-summary">
      {config.strict && <p className="text-xs">{t("markets.strict")}</p>}
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2 max-sm:grid-cols-1">
        {summary.map(({ name, codes }) => <div key={name} className="contents">
          <dt>{name}</dt>
          <dd><MarketOrder codes={codes} countries={data.edition_countries} /></dd>
        </div>)}
      </dl>
    </div>}
  </div>);
  const toggleResults = visible.length < allowed.length &&
    <Button size="sm" onClick={() => setAll(!all)}>{t(all ? "markets.preferred" : "markets.all")}</Button>;
  const notices = <>
    {!!items.length && !allowed.length && <p role="status">{t("markets.empty")}</p>}
    {changed && <p role="status" data-testid="edition-markets-changed">{t(applied !== undefined ? "markets.changed" : "markets.saved")}</p>}
  </>;
  const feedback = data?.edition_countries && <>{toggleResults}{notices}</>;
  const controls = data?.edition_countries && <div className="space-y-2 text-xs">
    <div className="flex flex-wrap items-center gap-2">
      {!!summary.length && <div className="space-y-1" data-testid="edition-market-summary">
        <strong>{t(config.strict ? "markets.strict" : "markets.title")}</strong>
        {summary.map(({ name, codes }) => <div key={name} className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <span>{name}</span>
          <MarketOrder codes={codes} />
        </div>)}
      </div>}
      {toggleResults}
      {!draft && <Button size="sm" disabled={busy} variant="ghost" onClick={edit}>{t("markets.edit")}</Button>}
    </div>
    {editor}
    {notices}
  </div>;
  return { controls, preferences, feedback, editing: !!draft, list: all ? allowed : visible, prioritized: ranks.size > 0 };
}

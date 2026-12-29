import { type UseQueryResult, useQuery } from "@tanstack/react-query";
import { type Dispatch, type Ref, type SetStateAction, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import { type AlbumSummary, DESTINATIONS, destLabel, type Destination, type ExportPlan, type TrackView } from "../api/types";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { ExportAlbumCard } from "./ExportAlbumCard";
import { useExportListen } from "./ExportListen";
import type { LineTools } from "./ExportLineParts";
import { ExportTree } from "./ExportTree";
import { chipStates, groupAlbums, limitLines, matchesPreview, type PreviewQuery, type PreviewRow, rowState } from "./exportPreviewModel";
import { TrackTagsDrawer } from "./TrackTagsDrawer";
import { Button } from "./ui/Button";
import { FilterChip } from "./ui/FilterChip";
import { Segmented } from "./ui/Tabs";
import "./exportFiles.css";

export interface PreviewLayout {
  view: "albums" | "folders";
  /** albums the collector closed: everything else is open */
  closed: number[];
  filteredClosed?: number[];
  limit: number;
  query: PreviewQuery;
}
export const defaultQuery: PreviewQuery = { destination: "all", category: "all", state: "all", needle: "" };
export const defaultLayout: PreviewLayout = { view: "albums", closed: [], limit: 300, query: defaultQuery };

type Selection = { query: PreviewQuery; token: string; track: number; destination: Destination };

export function ExportFiles({ plan, rows, input, albums, tracks, layout, onLayout, statusRef, onForce }: {
  plan: ExportPlan;
  rows: PreviewRow[];
  /** the request behind the plan, null while the plan on screen is out of date */
  input: Parameters<typeof api.exportPlan>[0] | null;
  albums: AlbumSummary[];
  tracks: UseQueryResult<{ tracks: TrackView[] }>;
  layout: PreviewLayout;
  onLayout: Dispatch<SetStateAction<PreviewLayout>>;
  statusRef: Ref<HTMLParagraphElement>;
  onForce: LineTools["onForce"];
}) {
  const t = useT();
  const { actions: listen, comparison } = useExportListen(plan, input);
  const { view, limit, query } = layout;
  const setQuery = (change: Partial<PreviewQuery>) =>
    onLayout(current => ({ ...current, filteredClosed: [], limit: defaultLayout.limit, query: { ...current.query, ...change } }));
  const planned = DESTINATIONS.filter(d => plan.destinations.includes(d));
  // A plan can lose the destination the view was limited to.
  const only = planned.find(d => d === query.destination);
  const active = useMemo(() => ({ ...query, destination: only ?? "all" as const }), [query, only]);
  const dests = only ? [only] : planned;
  const label = (d: Destination) => destLabel(d, plan.labels);

  const summaries = useMemo(() => new Map(albums.map(album => [album.id, album])), [albums]);
  const names = useMemo(() => new Map(Object.keys(plan.albums).map(id => {
    const album = summaries.get(Number(id));
    return [Number(id), album ? `${albumTitle(album)} ${album.artist ?? ""}` : plan.albums[id]!];
  })), [plan, summaries]);
  const grouped = useMemo(() => groupAlbums(rows), [rows]);
  const trackCount = useMemo(() => grouped.reduce((sum, album) =>
    sum + album.lines.filter(line => line.kind === "track").length, 0), [grouped]);
  const found = useMemo(() => {
    const hits = new Set<number>();
    const counts: Partial<Record<string, number>> = {};
    let total = 0;
    for (const row of rows) {
      if (!matchesPreview(row, { ...active, state: "all" }, plan.ok, names.get(row.album_id))) continue;
      const state = rowState(row, plan.ok);
      counts[state] = (counts[state] ?? 0) + 1;
      total++;
      if (active.state === "all" || active.state === state) hits.add(row.id);
    }
    const matching = grouped.flatMap(album => {
      const lines = album.lines.filter(line => Object.values(line.cells).some(row => hits.has(row.id)));
      return lines.length ? { ...album, lines } : [];
    });
    return { hits, counts, total, matching, lines: matching.reduce((n, album) => n + album.lines.length, 0) };
  }, [rows, grouped, active, plan.ok, names]);
  const shown = useMemo(() => limitLines(found.matching, limit), [found, limit]);
  const outputs = useMemo(() => shown.flatMap(album => album.lines.flatMap(line =>
    Object.values(line.cells).filter(row => found.hits.has(row.id)))), [shown, found]);
  const filtered = active.destination !== "all" || active.category !== "all" || active.state !== "all" || !!active.needle.trim();
  const searching = active.state !== "all" || active.category !== "all" || !!active.needle.trim();

  const states = chipStates.filter(state => found.counts[state] || active.state === state);
  const showStates = states.length > 1 || active.state !== "all";

  // Opening search results must not change the collector's unfiltered layout.
  const closedKey = searching ? "filteredClosed" : "closed";
  const closed = layout[closedKey] ?? [];
  const sequence = useMemo(() => shown.flatMap(album =>
    view === "albums" && closed.includes(album.id) ? [] : album.lines.filter(line => line.kind === "track")
  ), [shown, view, closed]);

  // ---- tags of one output
  const [selection, setSelection] = useState<Selection | null>(null);
  const [opened, setOpened] = useState(0);
  const opener = useRef<HTMLButtonElement | null>(null);
  const anchor = useRef<{ element: Element; top: number } | null>(null);
  const position = selection && input && selection.token === plan.token
    ? sequence.findIndex(line => line.key === `track:${selection.track}`) : -1;
  const cells = sequence[position]?.cells;
  const selected = selection && cells?.[selection.destination];
  // Allow explicit format comparisons, but follow matching outputs when filters change.
  const current = selected && (selection?.query === query || found.hits.has(selected.id))
    ? selected : Object.values(cells ?? {}).find(row => found.hits.has(row.id));
  useEffect(() => {
    if (!selection) return;
    if (!current) setSelection(null);
    else if (selection.query !== query) {
      opener.current = null;
      setSelection({ ...selection, query, destination: current.destination });
    }
  }, [selection, current, query]);
  const request = current && input
    ? { ...input, token: plan.token, track_id: current.track_id, destination: current.destination } : null;
  const planTags = useQuery({
    queryKey: ["export-plan-tags", input?.workspace_id, request?.profile_id, request?.token, request?.track_id, request?.destination],
    queryFn: ({ signal }) => api.exportPlanTags(request!, signal),
    enabled: !!request,
    gcTime: 0,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const hold = (element: Element | null) => {
    anchor.current = element && { element, top: element.getBoundingClientRect().top };
  };
  // The panel narrows the list and can wrap its rows: keep the one just used where it was.
  const isOpen = !!current;
  useLayoutEffect(() => {
    const held = anchor.current;
    anchor.current = null;
    if (held?.element.isConnected) window.scrollBy({ top: held.element.getBoundingClientRect().top - held.top, behavior: "instant" });
  }, [isOpen]);

  const cellOf = (row: PreviewRow) => document.querySelector<HTMLButtonElement>(`[data-tags="${row.track_id}:${row.destination}"]`);
  const close = () => {
    const back = opener.current?.isConnected ? opener.current : current ? cellOf(current) : null;
    hold(back);
    opener.current = null;
    setSelection(null);
    back?.focus({ preventScroll: true });
  };
  const select = (row: PreviewRow) => setSelection({ query, token: plan.token, track: row.track_id, destination: row.destination });
  const step = (by: number) => {
    const line = sequence[position + by];
    if (!line || !current) return;
    const same = line.cells[current.destination];
    const row = same && found.hits.has(same.id) ? same : Object.values(line.cells).find(r => found.hits.has(r.id));
    if (!row) return;
    opener.current = null;
    select(row);
    document.querySelector(`[data-line="${line.key}"]`)?.scrollIntoView({ block: "nearest" });
  };
  const album = current && summaries.get(current.album_id);
  const formats = current ? planned.flatMap(d => rows.find(row => row.kind === "track" && row.track_id === current.track_id && row.destination === d) ?? []) : [];

  const tools: LineTools = {
    plan, listen, onForce, tagsAvailable: !!input,
    matches: row => found.hits.has(row.id),
    isOpen: row => !!current && current.id === row.id,
    onTags: (row, button) => {
      if (current?.id === row.id) {
        opener.current = button;
        close();
        return;
      }
      if (!current) hold(button);
      opener.current = button;
      setOpened(n => n + 1);
      select(row);
    },
  };
  const toggle = (id: number) => onLayout(value => ({ ...value,
    [closedKey]: closed.includes(id) ? closed.filter(x => x !== id) : [...closed, id] }));

  return (
    <section className="space-y-3" data-testid="plan-rows" aria-labelledby="export-files-title">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <h3 id="export-files-title" className="text-base font-semibold">{t("export.fileDetailsN", { n: rows.length })}</h3>
        <span className="text-xs text-zinc-600 dark:text-zinc-400" data-testid="plan-size">
          {t("count.album", { n: grouped.length })} · {t("count.track", { n: trackCount })}
        </span>
        {view === "albums" && grouped.length > 1 && !searching && (
          <button type="button" className="link text-xs" onClick={() => onLayout(value => ({ ...value, closed: value.closed.length ? [] : grouped.map(album => album.id) }))}>
            {t(closed.length ? "preview.expandAll" : "preview.collapseAll")}
          </button>
        )}
      </div>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm text-zinc-600 dark:text-zinc-400">
        <p>{t("preview.inspect")}</p>
        <details className="text-xs">
          <summary>{t("preview.listen")}</summary>
          <p className="mt-1">{t("listen.help")}</p>
        </details>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {planned.length > 1 && (
          <Segmented size="sm" label={t("export.destination")} value={active.destination}
            onChange={(destination) => {
              setQuery({ destination });
              const row = formats.find(r => r.destination === destination);
              if (row) select(row);
              else if (destination !== "all") setSelection(null);
            }}
            items={[{ value: "all" as const, label: planned.map(label).join(" + ") }, ...planned.map(d => ({ value: d, label: label(d) }))]} />
        )}
        <Segmented size="sm" value={view} onChange={(next) => onLayout(value => ({ ...value, view: next }))} label={t("export.outputView")}
          items={[{ value: "albums", label: t("preview.viewAlbums") }, { value: "folders", label: t("preview.viewFolders") }]} />
        <input className="input w-64 max-w-full" placeholder={t("preview.search")} aria-label={t("export.filterTheRows")}
          value={query.needle} onChange={(e) => setQuery({ needle: e.target.value })} />
      </div>
      {(showStates || active.category !== "all") && (
        <div className="flex flex-wrap items-center gap-1.5">
          {showStates && <>
            <FilterChip active={active.state === "all"} count={found.total} onClick={() => setQuery({ state: "all" })}>{t("preview.any")}</FilterChip>
            {states.map(state => (
              <FilterChip key={state} active={active.state === state} count={found.counts[state] ?? 0} onClick={() => setQuery({ state })}>{t(`preview.${state}`)}</FilterChip>
            ))}
          </>}
          {active.category !== "all" && (
            <FilterChip active onClick={() => setQuery({ category: "all" })}>{t(`preview.${active.category}`)}</FilterChip>
          )}
        </div>
      )}
      {filtered && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-600 dark:text-zinc-400">
          <p tabIndex={-1} ref={statusRef} role="status" data-testid="preview-results" className="scroll-mt-40">
            {t("preview.results", { matches: found.hits.size, total: rows.length })}
          </p>
          <Button size="sm" onClick={() => setQuery(defaultQuery)}>{t("preview.reset")}</Button>
          <span>{t("preview.scope")}</span>
        </div>
      )}
      {comparison}
      {shown.length === 0 ? <p className="py-4 text-center text-sm text-zinc-500 dark:text-zinc-400">{t("export.noRows")}</p>
        : view === "folders" ? <ExportTree key={plan.token} rows={outputs} tools={tools} />
        : <div className="export-files"><div className={`space-y-3 ${dests.length > 2 ? "export-many" : "export-columns"}`} data-testid="plan-albums">
          {shown.map(album => <ExportAlbumCard key={album.id} album={album} full={grouped.find(a => a.id === album.id)!} summary={summaries.get(album.id)}
            dests={dests} open={!closed.includes(album.id)} onToggle={() => toggle(album.id)} tools={tools} />)}
        </div></div>}
      {found.lines > limit && (
        <Button onClick={() => onLayout(value => ({ ...value, limit: value.limit + defaultLayout.limit }))}>
          {t("preview.moreLines", { n: found.lines - limit })}
        </Button>
      )}
      {/* outside the page: a theme with blurred cards would confine a fixed panel to its card */}
      {current && createPortal(
        <TrackTagsDrawer
          row={current}
          album={album ? [albumTitle(album), album.artist].filter(Boolean).join(" — ") : plan.albums[current.album_id]}
          plan={plan}
          formats={formats}
          onFormat={(row) => { opener.current = null; select(row); }}
          onStep={step}
          hasPrevious={position > 0}
          hasNext={position >= 0 && position < sequence.length - 1}
          focusKey={opened}
          source={tracks.data?.tracks.find(track => track.id === current.track_id)?.original_tags}
          planned={planTags.data}
          loading={planTags.isPending || tracks.isPending}
          error={planTags.error?.message}
          onClose={close}
        />, document.body)}
    </section>
  );
}

import { useListeners } from "../audio/listeners";
import { ListenerSelect } from "../components/Listeners";
import { SimilarMusic } from "../components/SimilarMusic";
import { LibraryMissing } from "../components/LibraryMissing";
import "../components/libraryControls.css";
import "./library.css";
import { LibraryMore, useLibraryPages } from "../components/LibraryPages";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChartNoAxesCombined, House, Disc3, Folder, Headphones, Music2, Tags, Users, FolderPlus, LayoutGrid, Library, Play, RefreshCw, Search, Table2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type {
  CreditRole, LibraryAlbum, LibraryFilters as FilterValues, LibraryFolder,
  LibraryQuery, LibraryQueueQuery, LibraryTagField,
} from "../api/types";
import { ExportFolderPicker } from "../components/ExportFolderPicker";
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import { LibraryHome } from "../components/LibraryHome";
import { useDiscoverySettings } from "../components/DiscoverySettings";
import { LibraryListening, ListeningStats } from "../components/LibraryListening";
import { LibraryInspection } from "../components/LibraryInspection";
import { LibraryStats, type Metric } from "../components/LibraryStats";
import { creditLabels } from "../components/LibraryNavigation";
import { LibraryFilters } from "../components/LibraryFilters";
import {
  LibraryArtists, LibraryDirectories, LibraryTags, releasePath, type ArtistView, type BrowseDirectory, type DrillValue,
} from "../components/LibraryNavigation";
import { LibraryAlbumResults, LibraryTrackResults, trackColumns, type TrackColumn } from "../components/LibraryResults";
import { libraryParams, libraryPlayTrack, useLibraryFormat } from "../components/libraryBrowse";
import { usePlayer } from "../components/Player";
import { SharedLibraryCollections } from "../components/SharedLibraryCollections";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { NavItem } from "../components/ui/NavItem";
import { Dialog } from "../components/ui/Dialog";
import { PageHeader } from "../components/ui/PageHeader";
import { useRememberVisit, useVisit } from "../hooks/useVisit";
import { usePersistentState } from "../hooks/usePersistentState";
import { fmtDateTime, useT } from "../i18n";
import { Loading } from "../components/ui/QueryState";


const muted = "text-sm text-zinc-500 dark:text-zinc-400";

const modeIcons = { albums: Disc3, tracks: Music2, artists: Users, tags: Tags, folders: Folder };
const modes = {
  albums: "library.albums", tracks: "library.tracks", artists: "library.artists", tags: "library.tags", folders: "library.folders",
} as const;

type BrowseView = {
  metric?: Metric;
  separateCopies?: boolean;
  groupEditions?: boolean;
  mode: keyof typeof modes;
  layout: "grid" | "table";
  text: string;
  folder: string;
  filters: FilterValues;
  columns: TrackColumn[];
  artist?: DrillValue<ArtistView | CreditRole>;
  artistRole?: ArtistView;
  tagPath?: LibraryTagField[];
  tagTrail?: DrillValue<LibraryTagField>[];
  directories?: BrowseDirectory[];
};
type SavedView = { name: string; view: BrowseView };

function playlistQuery(view: BrowseView, preferred: string): LibraryQuery {
  const dir = view.directories?.at(-1);
  const trail = [view.artist, ...(view.tagTrail ?? [])];
  return {
    ...view.filters, metric: view.metric?.metric, preferred_format: view.separateCopies ? "" : preferred, q: view.text.trim(),
    folder_id: dir?.folder_id ?? (view.folder ? Number(view.folder) : undefined), directory: dir?.path,
    drill: trail.flatMap(val => val ? [`${val.field}:${val.key}`] : []),
  };
}
const defaultView: BrowseView = {
  mode: "albums", layout: "grid", text: "", folder: "", filters: {},
  columns: ["album", "artist", "duration", "format", "resolution"],
};

declare module "@tanstack/react-router" {
  interface HistoryState {
    libraryVisit?: Pick<LibraryVisit, "panel" | "view" | "name" | "expanded">;
    libraryOrigin?: { query: LibraryQuery; filtered: boolean };
    checkFolder?: string;
    libraryFind?: string;
    libraryDiscography?: string;
  }
}

type Panel = "home" | "stats" | "browse";
type LibraryVisit = {
  panel: Panel;
  view: BrowseView;
  selected: number[];
  expanded: string[];
  rows: Record<string, number>;
  scroll: number;
  name?: string;
};

export function LibraryPage() {
  const entry = useRouterState({ select: s => s.location.state });
  return <LibraryBrowser key={entry.__TSR_key ?? entry.key} />;
}

function LibraryBrowser() {
  const t = useT();
  const qc = useQueryClient();
  const [picker, setPicker] = useState(false);
  const [remove, setRemove] = useState<LibraryFolder>();
  const navigate = useNavigate();
  const entry = useRouterState({ select: s => s.location.state });
  const visit = useVisit<LibraryVisit>("library");
  const restore = visit.initial;
  const initial = restore ?? entry.libraryVisit;
  const player = usePlayer();
  const [prefs] = useDiscoverySettings();
  const { preferred } = useLibraryFormat();
  const [panel, setPanel] = useState<Panel>(() => initial?.panel ??
    (prefs.start && !entry.libraryFind && !entry.libraryDiscography ? "home" : "browse"));
  const rows = useRef<Record<string, number>>(restore?.rows ?? {});
  const home = panel === "home";
  const browsing = panel === "browse";
  const [size, setSize] = usePersistentState("flacflow.library.coverSize", 180);
  const [preferredView, persist] = usePersistentState("flacflow.library.browse", defaultView);
  const [view, saveView] = useState<BrowseView>(() => {
    if (initial) return initial.view;
    const value = entry.libraryDiscography;
    if (value) return { ...defaultView, artist: { field: "main_artist", key: value, value } };
    if (entry.libraryFind) return { ...defaultView, text: entry.libraryFind };
    return preferredView;
  });
  useEffect(() => persist(view), [persist, view]);
  const [saved, setSaved] = usePersistentState<SavedView[]>("flacflow.library.savedViews", []);
  const [saveName, setSaveName] = useState<string>();
  const [smart, setSmart] = useState(false);
  const [savedName, setSavedName] = useState(initial?.name ?? "");
  const [expanded, setExpanded] = useState<string[]>(initial?.expanded ?? []);
  const [selected, setSelected] = useState<number[]>(restore?.selected ?? []);
  useRememberVisit(visit, () => ({
    panel, view, expanded, selected, rows: rows.current, scroll: window.scrollY, name: savedName,
  }));
  function go(next: Panel, target = view, name?: string) {
    if (panel === next && target === view) return;
    void navigate({ to: "/library", state: { libraryVisit: { panel: next, view: target, name, expanded } } });
  }
  function browse(patch: Partial<BrowseView>) {
    go("browse", { ...view, ...patch });
  }
  const [search, setSearch] = useState(view.text.trim());
  const { mode, text, filters, columns } = view;
  useEffect(() => {
    const timer = setTimeout(() => setSearch(text.trim()), 250);
    return () => clearTimeout(timer);
  }, [text]);
  function update(patch: Partial<BrowseView>, reset = false) {
    setPanel("browse");
    saveView({ ...view, ...patch });
    setSavedName("");
    if (reset) setSelected([]);
  }
  function startBrowse(filters: FilterValues, text = "") {
    const next = { ...defaultView, text, filters, columns, layout: view.layout };
    if (!text) return go("browse", next);
    // Keep the search input mounted while typing on Home.
    saveView(next);
    setSearch(text.trim());
    setSavedName("");
    setSelected([]);
    setPanel("browse");
    window.scrollTo(0, 0);
  }
  function toggle(ids: number[], checked: boolean) {
    setSelected((prev) => checked ? [...new Set([...prev, ...ids])] : prev.filter((id) => !ids.includes(id)));
  }
  const folders = useQuery({ queryKey: ["library", "folders"], queryFn: api.libraryFolders });
  const roots = folders.data ?? [];
  const [foldersOpen, setFoldersOpen] = useState(false);
  const artists = useQuery({
    queryKey: ["library", "folderArtists"],
    queryFn: api.libraryFolderArtists,
    enabled: foldersOpen && roots.length > 0,
  });
  const [dismissedScan, dismissScan] = usePersistentState<string | null>("flacflow.library.dismissedScan", null);
  const scan = useQuery({
    queryKey: ["library", "scan"], queryFn: api.libraryScan,
    refetchInterval: (q) => q.state.data?.status === "running" ? 1200 : false,
  });
  const state = scan.data;
  const running = state?.status === "running";
  const scanId = state?.scan_id;
  const dismiss = scanId ? { label: t("common.close"), onClick: () => dismissScan(scanId) } : undefined;
  const wasRunning = useRef(false);
  useEffect(() => {
    // A reconnect may have missed the completion event while polling continued.
    if (wasRunning.current && !running) {
      void qc.invalidateQueries({ queryKey: ["library"] });
      void qc.invalidateQueries({ queryKey: ["albums", "library"] });
    }
    wasRunning.current = running;
  }, [running, qc]);
  const active = roots.find((root) => String(root.id) === view.folder);
  const trail = view.tagTrail ?? [];
  const directories = view.directories?.filter((dir) => roots.some((root) => root.id === dir.folder_id)) ?? [];
  const directory = directories.at(-1);
  const tagDrill = trail.map((value) => `${value.field}:${value.key}`);
  const { id: listener } = useListeners();
  const grouped = mode === "albums" && view.groupEditions && !view.metric;
  const browseFormat = view.separateCopies ? "" : preferred;
  const query: LibraryQuery = {
    ...filters, edition_profile: grouped ? listener : undefined, metric: view.metric?.metric, preferred_format: browseFormat, q: search, folder_id: directory?.folder_id ?? active?.id, directory: directory?.path,
    drill: view.artist ? [`${view.artist.field}:${view.artist.key}`, ...tagDrill] : tagDrill,
  };
  const filtered = !!view.metric || !!search || !!query.directory || !!query.drill?.length || Object.values(filters).some((values) => values.length > 0);
  function openAlbum(album: LibraryAlbum, track?: number) {
    void navigate({ to: "/library/album/$albumId", params: { albumId: String(album.id) },
      search: { track }, state: { libraryOrigin: home ? { query: { preferred_format: preferred }, filtered: false } : { query: grouped ? { ...query, preferred_format: "" } : query, filtered } } });
  }
  const queryPage = (offset: number, limit: number) => {
    const params = libraryParams(query);
    params.set("offset", String(offset));
    params.set("limit", String(limit));
    return params;
  };
  const albums = useLibraryPages(["albums", query],
    (offset, limit, signal) => api.libraryAlbums(queryPage(offset, limit), signal),
    browsing && roots.length > 0 && mode === "albums");
  const tracks = useLibraryPages(["tracks", query],
    (offset, limit, signal) => api.libraryTracks(queryPage(offset, limit), signal),
    browsing && roots.length > 0 && mode === "tracks");
  const facets = useQuery({
    queryKey: ["library", "facets", browseFormat], queryFn: ({ signal }) => api.libraryFacets(signal, browseFormat), enabled: browsing && roots.length > 0,
  });
  const results = !browsing ? undefined : mode === "albums" ? albums : mode === "tracks" ? tracks : undefined;
  useEffect(() => {
    if (home && restore) return; // LibraryHome also restores horizontal shelf offsets.
    const top = restore?.scroll ?? 0;
    const apply = () => window.scrollTo({ top, behavior: "instant" });
    if (!top) { apply(); return; }
    // A group list or a results page can still be loading on Back.
    const observer = new ResizeObserver(() => {
      apply();
      if (window.scrollY >= top - 1) observer.disconnect();
    });
    observer.observe(document.body);
    const stop = () => observer.disconnect();
    const timeout = window.setTimeout(stop, 3000);
    window.addEventListener("wheel", stop);
    window.addEventListener("touchstart", stop);
    return () => {
      stop();
      window.clearTimeout(timeout);
      window.removeEventListener("wheel", stop);
      window.removeEventListener("touchstart", stop);
    };
  }, [restore, home]);
  const total = results?.total;
  const playback = useMutation({
    meta: { inline: true },
    mutationFn: ({ params }: { params: LibraryQueueQuery; track?: number; action: "playNow" | "playNext" | "append" }) => api.libraryQueue(params),
    onSuccess: ({ items }, { action, track }) => {
      const queue = items.map((item) => libraryPlayTrack(item, item.album));
      const resume = track === undefined ? undefined : queue[items.findIndex(item =>
        item.id === track || item.variants?.some(copy => copy.id === track))];
      if (resume) player.play(resume, queue, 0);
      else if (queue.length) player[action](queue);
    },
  });
  function play(scope: LibraryQueueQuery["scope"], action: "playNow" | "playNext" | "append" = "playNow") {
    player.prepareAudio();
    const selection = selected.length ? mode === "albums" ? { album_ids: selected } : { track_ids: selected } : {};
    playback.mutate({ params: { ...query, ...selection, scope }, action });
  }
  const change = useMutation({
    meta: { inline: true },
    mutationFn: async (run: () => Promise<unknown>) => { await run(); },
    onSuccess: async () => {
      setRemove(undefined);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["library"] }),
        qc.invalidateQueries({ queryKey: ["albums", "library"] }),
      ]);
    },
  });
  const busy = change.isPending || running;
  const error = change.error ?? folders.error ?? scan.error ?? results?.error ?? facets.error ?? playback.error;
  const [compact, setCompact] = useState(() => window.matchMedia("(max-width: 760px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 760px)");
    const updateSize = () => setCompact(media.matches);
    media.addEventListener("change", updateSize);
    return () => media.removeEventListener("change", updateSize);
  }, []);
  const [showColumns, setShowColumns] = useState(false);
  const scope = <>
    {mode === "albums" && !view.metric && <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={!!view.groupEditions} onChange={(e) => update({ groupEditions: e.target.checked }, true)} />
      {t("editions.group")}
    </label>}
    {((facets.data?.facets.format.length ?? 0) > 1 || view.separateCopies) && <label>
      <span className="sr-only">{t("library.copies")}</span>
      <select className="select max-w-full" value={view.separateCopies ? "each" : "group"}
        onChange={e => update({ separateCopies: e.target.value === "each" }, true)}>
        <option value="group">{t("library.groupFormats")}</option>
        <option value="each">{t("library.eachFormat")}</option>
      </select>
    </label>}
    {roots.length > 1 && <select className="select max-w-full sm:max-w-xs" value={active?.id ?? ""} aria-label={t("library.all")}
      onChange={(e) => update({ folder: e.target.value, directories: [] }, true)}>
      <option value="">{t("library.all")}</option>
      {roots.map((r) => <option key={r.id} value={r.id}>{r.path}</option>)}
    </select>}
  </>;
  const viewActions = (
    <div className="flex flex-wrap items-start justify-end gap-2">
      {!compact && scope}
      <div className="flex flex-wrap items-center gap-2">
        {mode === "tracks" && <div className="text-sm">
          <Button aria-expanded={showColumns} onClick={() => setShowColumns(!showColumns)}>{t("library.columns")}</Button>
          {showColumns && <div className="card mt-1 px-2">
            {Object.entries(trackColumns).map(([key, label]) => {
              const col = key as TrackColumn;
              return <label key={col} className="flex items-center gap-2 py-1">
                <input type="checkbox" checked={columns.includes(col)} onChange={(e) => update({
                  columns: (Object.keys(trackColumns) as TrackColumn[]).filter((value) =>
                    value === col ? e.target.checked : columns.includes(value)),
                })} />
                {t(label)}
              </label>;
            })}
          </div>}
        </div>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {saved.length > 0 && <Button size="sm" onClick={() => { playback.reset(); setSmart(true); }}>{t("smart.title")}</Button>}
        {saved.length > 0 && <select className="select max-w-48" value={savedName} aria-label={t("library.savedViews")}
          onChange={(e) => {
            const found = saved.find((entry) => entry.name === e.target.value);
            if (!found) { setSavedName(""); return; }
            go("browse", found.view, found.name);
          }}>
          <option value="">{t("library.savedViews")}</option>
          {saved.map(({ name }) => <option key={name}>{name}</option>)}
        </select>}
        {savedName && <Button size="sm" variant="ghost" onClick={() => {
          setSaved(saved.filter((entry) => entry.name !== savedName));
          setSavedName("");
        }}>{t("library.removeView")}</Button>}
        <Button onClick={() => setSaveName("")}>{t("library.saveView")}</Button>
      </div>
    </div>
  );
  const selectedIds = new Set(selected);
  const hasUnavailable = results?.items.some(item => selectedIds.has(item.id) && !item.available);
  const actions = <>
    {selected.length > 0 && <>
      <span className="text-sm">{t("library.selected", { n: selected.length })}</span>
      <Button size="sm" variant="ghost" onClick={() => setSelected([])}>{t("library.clearSelection")}</Button>
    </>}
    <Button variant="primary" size="sm" icon={Play} disabled={playback.isPending || search !== text.trim()}
      onClick={() => play("matches")}>{t(selected.length ? filtered && mode === "albums" ? "library.playSelectedMatches" : "library.playSelected" : "library.playResults")}</Button>
    <Button size="sm" disabled={playback.isPending || search !== text.trim()} onClick={() => play("matches", "playNext")}>{t("player.playNext")}</Button>
    <Button size="sm" disabled={playback.isPending || search !== text.trim()} onClick={() => play("matches", "append")}>{t("player.appendQueue")}</Button>
    {selected.length > 0 && mode === "albums" && filtered && <Button size="sm" disabled={playback.isPending || search !== text.trim()}
      onClick={() => play("albums")}>{t("library.playSelectedAlbums")}</Button>}
    {hasUnavailable && <LibraryMissing scope={mode === "albums" ? "albums" : "tracks"} ids={selected}
      onRemoved={() => setSelected([])} />}
  </>;
  const add = <Button size={roots.length ? "sm" : "md"} icon={FolderPlus} disabled={busy} variant="primary" data-testid="library-add"
    onClick={() => setPicker(true)}>{t("library.add")}</Button>;
  return <div className="library-page space-y-3">
    <PageHeader title={t("nav.library")} subtitle={t("library.intro")} actions={<><ListenerSelect />{!folders.isPending && !roots.length && <><LibraryListening /><SharedLibraryCollections /></>}</>} />
    {error && !remove && <Alert tone="error">{error.message}</Alert>}
    {folders.isPending && <Loading />}
    {state && running && <Alert data-testid="library-scanning">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="break-all">{t("library.progress", { path: state.path ?? "", n: state.files })}</span>
        <Button size="sm" disabled={change.isPending} onClick={() => change.mutate(api.libraryCancel)}>{t("common.stop")}</Button>
      </div>
    </Alert>}
    {state && (!scanId || dismissedScan !== scanId) && <>
      {state.status === "error" && state.error && <Alert dismiss={dismiss} tone="error">{t.msg(state.error)}</Alert>}
      {state.status === "cancelled" && <Alert dismiss={dismiss}>
        {t(roots.some(r => r.id === state.folder_id && r.scanned_at) ? "library.cancelled" : "library.stopped")}
      </Alert>}
      {state.status === "done" && state.skipped > 0 && <Alert dismiss={dismiss} tone="warn">
        {t("library.skipped", { n: state.skipped, path: state.path ?? "" })}
      </Alert>}
    </>}
    {!roots.length && folders.isSuccess && !running && <div className="card flex flex-col items-center gap-3 p-10 text-center">
      <Library size={36} aria-hidden className="text-indigo-500" />
      <h2 className="text-lg font-semibold">{t("library.start")}</h2>
      <p className={`max-w-xl ${muted}`}>{t("library.help")}</p>
      {add}
    </div>}
    {roots.length > 0 && <>
      <div className="library-shell">
        <aside className="library-rail card" aria-label={t("nav.library")}>
          <div className="library-group">
            <h2>{t("library.explore")}</h2>
            <NavItem icon={House} current={home}
              onClick={() => go("home")}>{t("discover.home")}</NavItem>
          {(Object.keys(modes) as BrowseView["mode"][]).map((value) => <NavItem key={value} icon={modeIcons[value]}
            current={browsing && mode === value}
            onClick={() => { if (!browsing || value !== mode) browse({ mode: value }); }}>{t(modes[value])}</NavItem>)}
          </div>
          <div className="library-group">
            <h2>{t("library.music")}</h2>
            <NavItem icon={Headphones} onClick={player.openDetails}>{t("player.nowPlaying")}</NavItem>
            <LibraryListening nav />
            <NavItem icon={ChartNoAxesCombined} current={panel === "stats"}
              onClick={() => go("stats")}>{t("listening.overview")}</NavItem>
            <SharedLibraryCollections nav />
          </div>
          <div className="library-group">
      <LibraryStats active={view.metric} choose={(metric) => {
        if (!metric) return browse({ metric: undefined });
        go("browse", { ...defaultView, mode: "tracks", columns, metric });
      }} />
          </div>
        </aside>
        <div className="min-w-0 space-y-3">
      <div className="card library-roots p-3" data-testid="library-roots">
      <details onToggle={event => setFoldersOpen(event.currentTarget.open)}>
        <summary className="library-folder-toggle cursor-pointer rounded-control py-1 text-sm font-semibold wrap-anywhere">
          {t("library.roots", { n: roots.length })}
        </summary>
        <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm tabular-nums">
          <strong>{t("library.indexTotal")}</strong>
          {artists.data && <span>{t("count.artist", { n: artists.data.total })}</span>}
          <span>{t("count.album", { n: roots.reduce((n, r) => n + r.albums, 0) })}</span>
          <span>{t("count.track", { n: roots.reduce((n, r) => n + r.tracks, 0) })}</span>
        </div>
        {artists.error && <Alert tone="error">{artists.error.message}</Alert>}
        <p className={`my-2 ${muted}`}>{t("library.refreshHelp")}</p>
        <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
          {roots.map((r) => <li key={r.id} className="flex flex-wrap items-center gap-3 py-2">
            <div className="min-w-0 flex-1 basis-64 text-sm">
              <div className="break-all font-medium">{r.path}</div>
              <div className="my-1 flex flex-wrap gap-x-3 tabular-nums">
                {artists.data && <span>{t("count.artist", { n: artists.data.folders[r.id] ?? 0 })}</span>}
                <span>{t("count.album", { n: r.albums })}</span>
                <span>{t("count.track", { n: r.tracks })}</span>
              </div>
              <span className={muted}>{t(r.kind === "reference" ? "library.reference" : "library.export")} · {r.scanned_at ? fmtDateTime(r.scanned_at) : t("library.unscanned")}</span>
              {!r.available && <Badge tone="warn">{t("library.offline")}</Badge>}
            </div>
            {r.available && <Link className="link text-sm" to="/tools/folder-check" state={{ checkFolder: r.path }}>{t("cons.title")}</Link>}
            <Button size="sm" icon={RefreshCw} disabled={busy} onClick={() => change.mutate(() => api.libraryRefresh(r.id))}>{t("library.refresh")}</Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => { change.reset(); setRemove(r); }}>{t("library.forget")}</Button>
          </li>)}
        </ul>
      </details>
      <div className="library-root-actions flex flex-wrap items-center gap-2">
        {roots.length === 1 && <Button className="library-quick-refresh" size="sm" icon={RefreshCw} disabled={busy}
          onClick={() => change.mutate(() => api.libraryRefresh(roots[0]!.id))}>{t("library.refresh")}</Button>}
        <LibraryInspection />
        {add}
      </div>
      </div>
      <div className="library-search card">
        <label className="relative min-w-0 flex-1">
          <Search size={16} aria-hidden className="absolute top-1/2 left-3 -translate-y-1/2 text-zinc-400" />
          <input type="search" className="input w-full !pl-9" data-testid="library-search" value={browsing ? text : ""} maxLength={300}
            aria-label={t("library.search")} placeholder={t("library.search")} onChange={(e) => browsing ? update({ text: e.target.value }, true) : startBrowse({}, e.target.value)} />
        </label>
          {browsing && mode === "albums" && <>
            <Button icon={LayoutGrid} iconOnly label={t("library.grid")} aria-pressed={view.layout === "grid"}
              onClick={() => update({ layout: "grid" })} />
            <Button icon={Table2} iconOnly label={t("library.table")} aria-pressed={view.layout === "table"}
              onClick={() => update({ layout: "table" })} />
            {view.layout === "grid" && <input type="range" className="library-scale" min={140} max={280} step={10}
              aria-label={t("library.coverSize")} title={t("library.coverSize")} value={size} onChange={e => setSize(e.target.valueAsNumber)} />}
          </>}
      </div>
      {panel === "stats" ? <ListeningStats /> : home ? <LibraryHome rows={rows} open={openAlbum} scroll={restore?.scroll}
        browse={startBrowse}
        play={(album, append, track) => {
          player.prepareAudio();
          playback.mutate({ params: { preferred_format: preferred, scope: "albums", album_ids: [album.id] }, track, action: append ? "append" : "playNow" });
        }} /> : <>
      {compact && <div className="flex flex-wrap items-center gap-2 empty:hidden">{scope}</div>}
      <div className="library-filter-row">
        <LibraryFilters expanded={expanded} toggle={(field, open) => setExpanded(prev =>
          prev.includes(field) === open ? prev : open ? [...prev, field] : prev.filter(key => key !== field))}
          options={facets.data?.facets} values={filters} change={(next) => update({ filters: next }, true)} />
        {compact ? <details className="library-views text-sm">
          <summary className="cursor-pointer px-2 py-1.5 font-medium">{t("library.views")}</summary>
          {viewActions}
        </details> : viewActions}
      </div>
      {(facets.data?.legacy_tracks ?? 0) > 0 && <Alert>{t("library.refreshMetadata")}</Alert>}
      {(view.artist || trail.length > 0 || directories.length > 0) && <div className="flex flex-wrap gap-2">
        {view.artist && <Button size="sm" icon={X} title={t("library.removeScope", { value: view.artist.value })}
          onClick={() => browse({ artist: undefined })}>
          {t(creditLabels[view.artist.field])}: {view.artist.value}
        </Button>}
        {trail.map(({ field, value }, i) => <Button size="sm" icon={X} key={field}
          title={t("library.removeScope", { value })} onClick={() => browse({ tagTrail: trail.slice(0, i) })}>
          {value}
        </Button>)}
        {directories.map(({ path, name }, i) => <Button size="sm" icon={X} key={path}
          title={t("library.removeScope", { value: path })} onClick={() => browse({ directories: directories.slice(0, i) })}>
          <span className="max-w-56 truncate">{name}</span>
        </Button>)}
      </div>}
      {mode === "artists" && <LibraryArtists role={view.artistRole ?? "albumartist"} query={{ ...query, drill: tagDrill }}
        changeRole={(artistRole) => update({ artistRole }, true)} choose={(artist) => browse({ artist, mode: "albums" })} />}
      {mode === "tags" && <LibraryTags path={view.tagPath ?? releasePath} trail={trail} query={query}
        changePath={(tagPath) => update({ tagPath, tagTrail: [] }, true)} changeTrail={(tagTrail) => browse({ tagTrail })}
        open={(mode) => browse({ mode })} />}
      {mode === "folders" && <LibraryDirectories current={directory?.path ?? active?.path} query={query}
        choose={(dir) => browse({ directories: [...directories, dir] })} open={(mode) => browse({ mode })} />}
      {results?.isPending && <Loading />}
      {total === 0 && !running && <p role="status" className={muted}>{t(filtered ? "library.noResults" : "library.empty")}</p>}
      {total !== undefined && total > 0 && <div className="flex flex-wrap items-center gap-2">
        <span className={`${muted} mr-2 tabular-nums`}>{results?.items.length} / {total}</span>
        {!selected.length && actions}
      </div>}
      {!!results && (playback.data?.unavailable ?? 0) > 0 && <p role="status" className={muted}>
        {t("library.playSkipped", { n: playback.data?.unavailable ?? 0 })}
      </p>}
      {mode === "albums" && view.artist && <h2 className="library-artist">{view.artist.value}</h2>}
      {mode === "albums" && view.artist?.field === "main_artist" && <SimilarMusic key={view.artist.key} kind="artist"
        artist={view.artist.value} load={(signal, lastfm) => api.similarArtists(view.artist!.value, signal, lastfm)} />}
      {mode === "albums" && <LibraryAlbumResults size={size}
        play={album => {
          player.prepareAudio();
          playback.mutate({ params: { ...query, album_ids: [album.id], scope: "albums" }, action: "playNow" });
        }} albums={albums.items} grid={view.layout === "grid"}
        open={openAlbum} selected={selected} toggle={toggle} />}
      {mode === "tracks" && <LibraryTrackResults tracks={tracks.items} columns={columns}
        playCopy={id => {
          player.prepareAudio();
          playback.mutate({ params: { preferred_format: "", track_ids: [id] }, action: "playNow" });
        }} open={openAlbum} selected={selected} toggle={toggle} />}
      {results && <LibraryMore results={results} />}
      {results && selected.length > 0 && <div data-testid="library-selection" role="group"
        aria-label={t("library.selected", { n: selected.length })}
        className="card sticky bottom-[calc(0.5rem+var(--player-h,0px))] z-20 flex max-h-[35dvh] flex-wrap items-center gap-2 overflow-auto p-3 shadow-lg">
        {actions}
      </div>}
      </>}
        </div>
      </div>
    </>}
    {smart && <Dialog open title={t("smart.title")} onClose={() => setSmart(false)}
      footer={<Button onClick={() => setSmart(false)}>{t("common.close")}</Button>}>
      <p className={muted}>{t("smart.help")}</p>
      {saved.map(entry => {
        const params = playlistQuery(entry.view, preferred);
        const missing = params.folder_id != null && !roots.some(r => r.id === params.folder_id);
        return <div key={entry.name} className="flex flex-wrap items-center gap-2 border-b border-zinc-500/25 py-2">
          <strong className="min-w-32 flex-1 break-words">{entry.name}</strong>
          {missing ? <Badge tone="warn">{t("library.offline")}</Badge> :
            (["playNow", "playNext", "append"] as const).map(action =>
              <Button key={action} size="sm" disabled={playback.isPending} onClick={() => {
                if (action === "playNow") player.prepareAudio();
                playback.mutate({ params, action }, { onSuccess: ({ items }) => { if (items.length) setSmart(false); } });
              }}>{t(action === "playNow" ? "player.play" : action === "playNext" ? "player.playNext" : "player.appendQueue")}</Button>)}
        </div>;
      })}
      <div role="status">{playback.error?.message ?? (playback.isPending ? t("common.loading")
        : playback.data && !playback.data.items.length ? t("smart.empty") : null)}</div>
    </Dialog>}
    {saveName !== undefined && <Dialog enterPrimary open size="sm" title={t("library.saveView")} onClose={() => setSaveName(undefined)} footer={<>
      <Button onClick={() => setSaveName(undefined)}>{t("common.cancel")}</Button>
      <Button variant="primary" type="submit" form="library-save-view" disabled={!saveName.trim() || saved.some((entry) => entry.name === saveName.trim())}>
        {t("common.save")}
      </Button>
    </>}>
      <form id="library-save-view" onSubmit={(e) => {
        e.preventDefault();
        const name = saveName.trim();
        if (!name || saved.some((entry) => entry.name === name)) return;
        setSaved([...saved, { name, view }]);
        setSavedName(name);
        setSaveName(undefined);
      }}>
        <label className="grid gap-2 text-sm">{t("library.viewName")}
          <input className="input" value={saveName} maxLength={80} onChange={(e) => setSaveName(e.target.value)} />
        </label>
      </form>
    </Dialog>}
    <ExportFolderPicker open={picker} initial="" kind="check" title={t("library.add")} onCancel={() => setPicker(false)}
      onPick={(path) => { setPicker(false); change.mutate(() => api.libraryAdd(path)); }} />
    {remove && <Dialog open destructive busy={change.isPending} title={t("library.forget")} onClose={() => setRemove(undefined)}
      footer={<><Button disabled={change.isPending} onClick={() => setRemove(undefined)}>{t("common.cancel")}</Button>
        <Button variant="danger" disabled={busy} onClick={() => change.mutate(() => api.libraryRemove(remove.id))}>{t("library.forget")}</Button></>}>
      <p className="break-all">{t("library.confirm", { path: remove.path })}</p>
      {change.error && <Alert tone="error">{change.error.message}</Alert>}
    </Dialog>}
  </div>;
}

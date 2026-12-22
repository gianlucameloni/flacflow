import { originalColumns } from "../grid/originals";
import { ArrowDown, ArrowUp, ChevronDown, Columns3, Layers, PanelRight, X } from "lucide-react";
import { type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { TrackRow } from "../api/types";
import { COMMON_KEYS, FIXED_LABELS, FIXED_TAGS, REQUIRED_TAGS, isTextEntry, isValidKey, unionKeys } from "../grid/tags";
import { usePersistentState } from "../hooks/usePersistentState";
import { useTrackActions } from "../hooks/useTrackActions";
import { GridLayouts, useGridLayouts } from "./GridLayouts";
import { useWorkbenchCommands } from "../hooks/useCommands";
import { MoveDialog } from "./AlbumDialogs";
import { BulkDialog, type BulkSpec } from "./BulkDialog";
import { Popover, MenuHeading, MenuItem, MenuSep, anchorOf, type Anchor } from "./Popover";
import { ChangedLegend, WorkspaceActionBar } from "./WorkspaceActionBar";
import { albumQueue, toPlayItem, usePlayer } from "./Player";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { SelectionPanel } from "./SelectionPanel";
import { SpectrogramDialog } from "./SpectrogramDialog";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import {
  EMPTY_LAYOUT,
  type GridLayout,
  type GridMode,
  isColumnHidden,
  isMultiDisc,
  orderedColumnIds,
  tagColId,
  withHidden,
} from "../grid/layout";
import { TrackGrid, defaultColumnIds } from "./TrackGrid";
import { labelMap, useT } from "../i18n";

const NO_SELECTION: ReadonlySet<number> = new Set();

function focusFilter(workbench: HTMLDivElement | null): boolean {
  const input = workbench?.querySelector<HTMLInputElement>("[data-filter-input]");
  if (!input) return false;
  input.focus();
  input.select();
  return true;
}

function columnLabel(id: string, key?: string): string {
  if (id.startsWith("preview:")) return id.slice(8) + " ↗";
  if (key !== undefined) return FIXED_LABELS[key.toUpperCase()] ?? key;
  return labelMap("columnName")[id] ?? id;
}

/** Live `window.matchMedia` flag. */
function useMediaQuery(q: string): boolean {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    on();
    return () => mq.removeEventListener("change", on);
  }, [q]);
  return m;
}

/**
 * The tag-grid workbench shared by the album page and the all-tracks view: the one toolbar (filter, count | advanced tools,
 * columns, edit panel) that turns into the selection bar, the editable grid with its hint bar and the
 * selection side panel. The pages own the
 * selection and the data; everything else (layout persistence, dialogs, edits) lives here.
 */
export function TrackWorkbench({
  tracks,
  allTracks,
  mode,
  groupByAlbum,
  showAlbumHeaders,
  selection,
  onSelectionChange,
  filter,
  filters,
  selectionExtra,
  countLabel,
  view,
  onRunPipeline,
  checkRequest,
  initialTrackId,
  focusRequest,
  forceColumns: requiredColumns,
  onQualityReport,
}: {
  tracks: TrackRow[];
  /** unfiltered data (selection pruning, known tag keys) */
  allTracks: TrackRow[];
  mode: GridMode;
  groupByAlbum?: boolean;
  showAlbumHeaders?: boolean;
  selection: ReadonlySet<number>;
  onSelectionChange: (next: Set<number>) => void;
  /** Text filter, also shown on demand during selection. */
  filter: ReactNode;
  /** Other filter controls of the page. */
  filters?: ReactNode;
  selectionExtra?: ReactNode;
  /** muted text next to the filters, e.g. "12 / 40 tracce" */
  countLabel?: ReactNode;
  /** grouping options of the "Raggruppa" menu (all-tracks view only) */
  view?: { group: boolean; setGroup: (v: boolean) => void; headers: boolean; setHeaders: (v: boolean) => void };
  /** "Applica regole a n" of the selection bar; receives the selected ids */
  onRunPipeline: (selectedIds: number[]) => void;
  /** request for "Avvia verifica integrità" / "Avvia analisi" given the selected ids */
  checkRequest: (selectedIds: number[]) => { all?: boolean; album_ids?: number[]; track_ids?: number[] };
  /** a status item asked to edit one tag of the selection: open the panel and focus that field */
  initialTrackId?: number;
  focusRequest?: { tag: string; id: number } | null;
  /** columns the page wants visible right now (e.g. Integrity while filtering on its problems); not saved */
  forceColumns?: string[];
  onQualityReport?: () => void;
}) {
  const t = useT();
  const actions = useTrackActions();
  const gridLayouts = useGridLayouts(mode);
  const { layout: savedLayout, edit: setLayout } = gridLayouts;
  const [layoutsOpen, setLayoutsOpen] = useState(false);
  const knownKeys = useMemo(() => unionKeys(allTracks), [allTracks]);
  const [allTags, setAllTags] = useState(false);
  const forceColumns = useMemo(() => {
    if (!allTags) return requiredColumns;
    const tags = [...FIXED_TAGS, ...REQUIRED_TAGS, ...knownKeys];
    return [...new Set([...(requiredColumns ?? []), ...tags.map(tagColId)])];
  }, [allTags, requiredColumns, knownKeys]);
  const layout = useMemo<GridLayout>(
    () =>
      forceColumns && forceColumns.length > 0
        ? { ...savedLayout, hidden: savedLayout.hidden.filter((h) => !forceColumns.includes(h)), shown: [...new Set([...(savedLayout.shown ?? []), ...forceColumns])] }
        : savedLayout,
    [savedLayout, forceColumns],
  );
  const workbenchRef = useRef<HTMLDivElement>(null);
  const [filterOnSelection, setFilterOnSelection] = useState(false);
  const [visibleIds, setVisibleIds] = useState<number[]>(() => tracks.map(track => track.id));
  const [bulk, setBulk] = useState<{ spec: BulkSpec; selectedIds: number[]; visibleIds: number[] } | null>(null);
  const [menu, setMenu] = useState<{ kind: "columns" | "add" | "view"; anchor: Anchor } | null>(null);
  // side panel: inline from 1280 px (open by default, the user's choice is remembered), overlay drawer below.
  // New key (DESIGN 18.11): what earlier versions stored under "flacflow.panelOpen" was the old default, not a choice.
  const wide = useMediaQuery("(min-width: 1280px)");
  const [panelOpen, setPanelOpen] = usePersistentState("flacflow.panelOpen.v2", true);
  const [hintDismissed, setHintDismissed] = usePersistentState("flacflow.hint.editing", false);
  // null = never chosen: explicit row selection opens the drawer on narrow screens.
  const [autoOpenChoice, setAutoOpen] = usePersistentState<boolean | null>("flacflow.panelAutoOpen", null);
  const autoOpen = autoOpenChoice ?? !wide;
  const [drawerOpen, setDrawerOpen] = useState(false);
  const open = wide ? panelOpen : drawerOpen;
  const setOpen = (v: boolean) => (wide ? setPanelOpen(v) : setDrawerOpen(v));
  const [moveIds, setMoveIds] = useState<number[] | null>(null);
  const [spectroId, setSpectroId] = useState<number | null>(null);
  const [newCol, setNewCol] = useState("");

  const [profileId] = usePersistentState<number | null>("flacflow.exportProfile", null);
  const workspace = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const selectedProfile = workspace.data?.assisted?.profile_id ?? profileId;
  const profile = profiles.data?.find(p => p.id === selectedProfile) ?? profiles.data?.[0];
  const originals = useMemo(() => originalColumns(profile, allTracks), [profile, allTracks]);

  const changeGridSelection = (next: Set<number>, explicit?: boolean) => {
    onSelectionChange(next);
    if (explicit && autoOpen && next.size > 0 && !open) setOpen(true);
  };
  useEffect(() => {
    if (!focusRequest) return;
    if (wide) setPanelOpen(true);
    else setDrawerOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusRequest?.id]);
  useEffect(() => {
    if (!open || wide) return;
    const drawer = workbenchRef.current?.querySelector<HTMLElement>('[data-testid="side-drawer"]');
    if (!drawer) return;
    const previous = document.activeElement;
    const controls = () => [...drawer.querySelectorAll<HTMLElement>(
      "button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]"
    )].filter((el) => el.tabIndex >= 0 && el.getClientRects().length);
    if (!drawer.contains(previous)) controls()[0]?.focus({ preventScroll: true });
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || document.querySelector("dialog[open], [role=menu]")) return;
      if (e.key === "Escape") {
        e.preventDefault();
        setDrawerOpen(false);
      } else if (e.key === "Tab" && drawer.contains(document.activeElement)) {
        const list = controls();
        const first = list[0], last = list.at(-1);
        if (document.activeElement === (e.shiftKey ? first : last)) {
          e.preventDefault();
          (e.shiftKey ? last : first)?.focus();
        }
      }
    };
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("keydown", key, true);
      if (previous instanceof HTMLElement && document.activeElement === document.body) previous.focus({ preventScroll: true });
    };
  }, [open, wide]);

  // "Edit in the panel →" and the E key: open the panel and put the cursor in its first field
  const focusPanelField = () => {
    const root = workbenchRef.current?.querySelector('[data-testid="side-aside"], [data-testid="side-drawer"]');
    const el = root?.querySelector<HTMLElement>('[data-testid^="field-"] input:not([type="checkbox"]), [data-testid^="field-"] textarea');
    if (!el) return;
    el.focus();
    el.scrollIntoView?.({ block: "nearest" });
  };
  const openPanelAndFocus = () => {
    if (open) focusPanelField();
    else {
      setOpen(true);
      window.setTimeout(focusPanelField, 60);
    }
  };
  const showFilter = () => {
    setDrawerOpen(false);
    if (!focusFilter(workbenchRef.current)) setFilterOnSelection(true);
  };
  useWorkbenchCommands(showFilter, openPanelAndFocus, selection.size > 0);
  const focusPanelRef = useRef(openPanelAndFocus);
  focusPanelRef.current = openPanelAndFocus;
  useLayoutEffect(() => {
    if (filterOnSelection) focusFilter(workbenchRef.current);
  }, [filterOnSelection]);
  useEffect(() => {
    if (selection.size === 0) setFilterOnSelection(false);
  }, [selection.size]);
  // "/" focuses the filter. "E" opens the panel outside text fields and grid editing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return;
      if (isTextEntry(e.target) || document.querySelector("dialog[open], [role=menu]")) return;
      if (e.key === "/") {
        e.preventDefault();
        showFilter();
      } else if (e.key === "e" || e.key === "E") {
        e.preventDefault();
        focusPanelRef.current();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // drop selected ids that no longer exist (undo of a move, workspace changes...)
  useEffect(() => {
    const ids = new Set(allTracks.map((t) => t.id));
    const kept = [...selection].filter((id) => ids.has(id));
    if (kept.length !== selection.size) onSelectionChange(new Set(kept));
  }, [allTracks, selection, onSelectionChange]);

  // Keep the grid order for visible tracks. Append filtered or collapsed selections in album order.
  // An empty grid must remain empty, including when every group is collapsed.
  const hidden = useMemo(() => {
    const visible = new Set(visibleIds);
    return new Set(allTracks.filter(track => !visible.has(track.id)).map(track => track.id));
  }, [visibleIds, allTracks]);
  const selectedOrdered = (): number[] => [
    ...visibleIds.filter(id => selection.has(id)),
    ...[...hidden].filter(id => selection.has(id)),
  ];
  const visibleOrdered = () => visibleIds;
  const openBulk = (spec: BulkSpec) =>
    setBulk({ spec, selectedIds: selectedOrdered(), visibleIds: visibleOrdered() });

  const defs = defaultColumnIds(mode, knownKeys, layout, { grouped: groupByAlbum, headers: showAlbumHeaders !== false }, originals);
  const order = orderedColumnIds(layout, defs.map((d) => d.id));
  const defById = new Map(defs.map((d) => [d.id, d]));

  const setHidden = (id: string, hidden: boolean) => setLayout({ ...withHidden(savedLayout, id, hidden), order });
  // TrackGrid emits the displayed layout, which includes temporary visibility overrides.
  const saveGridLayout = (next: GridLayout) => {
    for (const id of forceColumns ?? []) {
      if (next.hidden.includes(id)) continue; // An explicit hide is a user preference.
      if (savedLayout.hidden.includes(id)) next = withHidden(next, id, true);
      else if (!savedLayout.shown?.includes(id)) next = { ...next, shown: next.shown?.filter((s) => s !== id) };
    }
    setLayout(next);
  };
  const shift = (id: string, dir: -1 | 1) => {
    const i = order.indexOf(id);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= order.length) return;
    const next = [...order];
    [next[i], next[j]] = [next[j] as string, next[i] as string];
    setLayout({ ...savedLayout, order: next });
  };

  const addColumn = () => {
    const key = newCol.trim();
    if (!key) return;
    if (!isValidKey(key)) {
      toast(t("workspace.invalidTagName"), "error");
      return;
    }
    const id = tagColId(key);
    const exists = defById.has(id);
    setLayout({
      ...withHidden(savedLayout, id, false),
      order,
      custom: exists ? savedLayout.custom : [...savedLayout.custom, key],
    });
    setNewCol("");
    setMenu(null);
    toast(exists ? t("workspace.columnShown", { key }) : t("workspace.columnAdded", { key }));
  };

  const albumIdsOfSelection = (): number[] => [
    ...new Set(allTracks.filter((t) => selection.has(t.id)).map((t) => t.album_id)),
  ];
  const nSel = selection.size;

  const player = usePlayer();
  const wsLoaded = useWorkspaceLoaded();
  const albumList = useQuery({ queryKey: ["albums"], queryFn: api.albums, retry: false, enabled: wsLoaded });
  const albumNames = useMemo(() => new Map((albumList.data ?? []).map((a) => [a.id, a.name ?? a.folder_name] as const)), [albumList.data]);
  const onPlay = (id: number, at?: number) => {
    const trk = allTracks.find((x) => x.id === id);
    if (!trk) return;
    const name = albumNames.get(trk.album_id);
    player.play(toPlayItem(trk, name), albumQueue(allTracks, trk, name), at);
  };
  // All tracks: when the selection is exactly every track of one album the panel edits that album (album mode, DESIGN 18.13)
  const fullAlbum = useMemo(() => {
    if (mode !== "all" || selection.size === 0) return null;
    const first = allTracks.find((x) => selection.has(x.id));
    if (!first) return null;
    const ofAlbum = allTracks.filter((x) => x.album_id === first.album_id);
    return ofAlbum.length === selection.size && ofAlbum.every((x) => selection.has(x.id)) ? ofAlbum : null;
  }, [mode, selection, allTracks]);
  const sidePanel = <SelectionPanel tracks={fullAlbum ?? allTracks} selection={fullAlbum ? NO_SELECTION : selection} actions={actions} knownKeys={knownKeys} focusRequest={focusRequest ?? null} albumView={mode === "album" || fullAlbum !== null} onSpectrogram={setSpectroId} onPlay={onPlay} />;
  const idsForRun = selectedOrdered();
  const album = mode === "album" ? albumList.data?.find(a => a.id === allTracks[0]?.album_id) : undefined;
  const eligible = new Set(albumList.data?.filter(a => !a.version_status).map(a => a.id));
  const rulesTrackIds = mode === "all"
    ? allTracks.filter(track => (!nSel || selection.has(track.id)) && eligible.has(track.album_id)).map(track => track.id)
    : undefined;
  const menuAt = (kind: "columns" | "view") => (e: { currentTarget: Element }) =>
    setMenu({ kind, anchor: anchorOf(e.currentTarget) });

  const nChanged = useMemo(() => allTracks.filter((x) => x.modified_keys.length > 0).length, [allTracks]);
  const idle = (
    <>
      {filter}
      {filters}
      {countLabel && (
        <span className="whitespace-nowrap text-xs text-zinc-500 dark:text-zinc-400" data-testid="track-count">
          {countLabel}
        </span>
      )}
      <ChangedLegend n={nChanged} />
    </>
  );
  const trailing = (
    <>
      {view && (
        <Button icon={Layers} data-testid="group-button" aria-haspopup="menu" onClick={menuAt("view")}>
          {t("workspace.groupMenu")} <ChevronDown size={14} aria-hidden />
        </Button>
      )}
      {allTags && <Button size="sm" icon={X} data-testid="restore-columns" onClick={() => setAllTags(false)}>{t("advanced.restore")}</Button>}
      <Button icon={Columns3} data-testid="columns-button" aria-haspopup="menu" onClick={menuAt("columns")}>
        {t("workspace.columns")} <ChevronDown size={14} aria-hidden />
      </Button>
      <Button
        variant={open ? "secondary" : "ghost"}
        icon={PanelRight}
        title={open ? t("workspace.closeTheSide") : t("workspace.openTheSide")}
        aria-pressed={open}
        data-testid="panel-toggle"
        onClick={() => setOpen(!open)}
      >
        {t("workspace.editPanel")}
      </Button>
    </>
  );

  return (
    <div className="space-y-3" ref={workbenchRef}>
      <WorkspaceActionBar
        mode={mode}
        album={album}
        onQualityReport={onQualityReport}
        onSpectrogram={setSpectroId}
        rulesTrackIds={rulesTrackIds}
        hiddenTrackIds={hidden}
        onVisibleOnly={() => onSelectionChange(new Set(visibleIds.filter(id => selection.has(id))))}
        idle={idle}
        selectionExtra={selectionExtra}
        trailing={trailing}
        selectionLabel={t("workspace.tracksSelectedN", { n: nSel })}
        nSelected={nSel}
        onClear={() => onSelectionChange(new Set())}
        onOpenPanel={openPanelAndFocus}
        allTracks={allTracks}
        selectedTrackIds={selectedOrdered}
        visibleTrackIds={visibleOrdered}
        selectedAlbumIds={albumIdsOfSelection}
        actionsHeading={nSel > 0 ? t("workspace.onTracksSelectedN", { n: nSel }) : t("workspace.onAllVisible")}
        controlsHeading={nSel > 0 ? t("workspace.onTracksSelectedN", { n: nSel }) : mode === "album" ? t("workspace.onThisAlbum") : t("workspace.onTheWhole")}
        checkRequest={() => checkRequest(idsForRun)}
        lyrics={{ albumIds: checkRequest([]).album_ids, albumLabel: t("lyrics.scopeThisAlbum"), trackIds: nSel > 0 ? idsForRun : undefined }}
        onRunPipeline={() => onRunPipeline(idsForRun)}
        rulesLabel={t("workspace.applyRulesToN", { n: rulesTrackIds?.length ?? nSel })}
        autoOpen={{ value: autoOpen, set: setAutoOpen }}
        onShowHint={() => setHintDismissed(false)}
      />
      {nSel > 0 && filterOnSelection && filter}

      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <TrackGrid
            initialTrackId={initialTrackId}
            originals={originals}
            knownKeys={knownKeys}
            tracks={tracks}
            mode={mode}
            groupByAlbum={groupByAlbum}
            showAlbumHeaders={showAlbumHeaders}
            selection={selection}
            onSelectionChange={changeGridSelection}
            onEditStart={() => setDrawerOpen(false)}
            actions={actions}
            layout={layout}
            onLayoutChange={saveGridLayout}
            onColumnAction={(action, tagKey) => openBulk({ action, tagKey })}
            onRowAction={(a) => a === "move" && setMoveIds(selectedOrdered())}
            onSpectrogram={setSpectroId}
            onPlay={onPlay}
            onOrder={setVisibleIds}
          />
          {!hintDismissed && (
            <p className="mt-2 flex items-start gap-2 rounded-md bg-zinc-100 px-3 py-1.5 text-xs text-zinc-600 dark:bg-zinc-800/60 dark:text-zinc-400" data-testid="edit-hint">
              <span className="min-w-0 flex-1">{t("workspace.editHint")}</span>
              <button type="button" className="shrink-0 rounded p-0.5 hover:bg-zinc-200 dark:hover:bg-zinc-700" aria-label={t("workspace.dismissHint")} title={t("workspace.dismissHint")} data-testid="edit-hint-dismiss" onClick={() => setHintDismissed(true)}>
                <X size={14} aria-hidden />
              </button>
            </p>
          )}
        </div>
        {wide && open && (
          <aside className="w-96 shrink-0" aria-label={t("workspace.selectionPanel")} data-testid="side-aside">
            {sidePanel}
          </aside>
        )}
      </div>
      {!wide && open && (
        <aside
          className="fixed bottom-[var(--player-h,0px)] right-0 top-[var(--header-h,3.5rem)] z-20 w-[min(26rem,100vw)] overflow-auto border-l border-zinc-200 bg-zinc-50 p-3 pt-10 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950"
          aria-label={t("workspace.selectionPanel")}
          role="dialog"
          data-testid="side-drawer"
        >
          <Button className="absolute right-3 top-2" size="sm" icon={X} onClick={() => setDrawerOpen(false)}>
            {t("common.close")}
          </Button>
          {sidePanel}
        </aside>
      )}

      <SpectrogramDialog track={allTracks.find((t) => t.id === spectroId) ?? null} onClose={() => setSpectroId(null)} onPlay={onPlay} />

      {menu?.kind === "columns" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="w-64 py-1" label={t("workspace.columns")}>
          <MenuItem data-testid="show-all-tags" onClick={() => { setAllTags(!allTags); setMenu(null); }}>
            {t(allTags ? "advanced.restore" : "advanced.allTags")}
          </MenuItem>
          <MenuSep />
          {order.map((id) => {
            const d = defById.get(id);
            const hidden = isColumnHidden(layout, id, isMultiDisc(tracks));
            return (
              <div key={id} className="flex items-center gap-2 px-3 py-1">
                <label className="flex min-w-0 flex-1 items-center gap-2">
                  <input type="checkbox" checked={!hidden} disabled={forceColumns?.includes(id)} onChange={(e) => setHidden(id, !e.target.checked)} />
                  <span className="truncate">{columnLabel(id, d?.key)}</span>
                </label>
                <Button variant="ghost" size="sm" iconOnly icon={ArrowUp} label={t("workspace.moveLeftNamed", { name: columnLabel(id, d?.key) })} onClick={() => shift(id, -1)} />
                <Button variant="ghost" size="sm" iconOnly icon={ArrowDown} label={t("workspace.moveRightNamed", { name: columnLabel(id, d?.key) })} onClick={() => shift(id, 1)} />
              </div>
            );
          })}
          <MenuSep />
          <MenuItem onClick={() => {
            setMenu(null);
            setLayoutsOpen(true);
          }}>{t("gridLayouts.title")}</MenuItem>
          <MenuItem onClick={() => setMenu({ kind: "add", anchor: menu.anchor })}>{t("workspace.addColumn")}</MenuItem>
          <MenuItem
            disabled={!layout.widths || Object.keys(layout.widths).length === 0}
            onClick={() => {
              const { widths: _w, ...rest } = savedLayout;
              setLayout(rest);
              setMenu(null);
            }}
          >
            {t("workspace.resetWidths")}
          </MenuItem>
          <MenuItem onClick={() => setLayout(EMPTY_LAYOUT)}>{t("common.defaults")}</MenuItem>
        </Popover>
      )}

      {menu?.kind === "view" && view && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="w-64 py-1" label={t("workspace.groupMenu")}>
          <MenuHeading>{t("workspace.grouping")}</MenuHeading>
          <label className="flex items-center gap-2 px-3 py-1.5">
            <input type="checkbox" checked={view.group} onChange={(e) => view.setGroup(e.target.checked)} />
            {t("workspace.groupByAlbum")}
          </label>
          <label className={`flex items-center gap-2 px-3 py-1.5 ${view.group ? "" : "opacity-50"}`}>
            <input type="checkbox" checked={view.headers} disabled={!view.group} onChange={(e) => view.setHeaders(e.target.checked)} />
            {t("workspace.showAlbumHeaders")}
          </label>
        </Popover>
      )}

      {menu?.kind === "add" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="w-64 p-3" label={t("workspace.addColumn2")}>
          <div className="space-y-2">
            <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("workspace.newTagColumn")}</div>
            <input
              autoFocus
              list="col-key-options"
              className="input"
              placeholder={t("workspace.eGGenre")}
              aria-label={t("workspace.tagName")}
              value={newCol}
              onChange={(e) => setNewCol(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && addColumn()}
            />
            <datalist id="col-key-options">
              {[...new Set([...COMMON_KEYS, ...knownKeys])].map((k) => (
                <option key={k} value={k} />
              ))}
            </datalist>
            <Button variant="primary" className="w-full" onClick={addColumn}>
              {t("common.add")}
            </Button>
          </div>
        </Popover>
      )}

      <GridLayouts open={layoutsOpen} onClose={() => setLayoutsOpen(false)} layouts={gridLayouts} />
      <BulkDialog
        spec={bulk?.spec ?? null}
        selectedIds={bulk?.selectedIds ?? []}
        visibleIds={bulk?.visibleIds ?? []}
        hiddenTrackIds={hidden}
        keys={[...new Set(["TITLE", "ARTIST", "ALBUM", "ALBUMARTIST", ...knownKeys])]}
        actions={actions}
        onClose={() => setBulk(null)}
      />
      <MoveDialog
        open={moveIds !== null}
        trackIds={moveIds ?? []}
        actions={actions}
        onClose={() => setMoveIds(null)}
      />
    </div>
  );
}

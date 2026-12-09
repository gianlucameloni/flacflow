import { ArrowDown, ArrowUp, AudioLines, ChevronDown, Columns3, Eye, Mic2, PanelRight, Play, ShieldCheck, Wrench, X } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { TrackRow } from "../api/types";
import { COMMON_KEYS, FIXED_LABELS, isValidKey, unionKeys } from "../grid/tags";
import { usePersistentState } from "../hooks/usePersistentState";
import { useTrackActions } from "../hooks/useTrackActions";
import { MergeDialog, MoveDialog } from "./AlbumDialogs";
import { BulkDialog, type BulkSpec } from "./BulkDialog";
import { Popover, MenuHeading, MenuItem, MenuSep, anchorOf, type Anchor } from "./Popover";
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
  TrackGrid,
  defaultColumnIds,
  isColumnHidden,
  isMultiDisc,
  orderedColumnIds,
  tagColId,
  withHidden,
} from "./TrackGrid";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { LyricsDialog } from "./LyricsDialog";
import { useIntegrityCheck } from "../hooks/useIntegrity";
import { labelMap, useT } from "../i18n";

function columnLabel(id: string, key?: string): string {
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
 * The tag-grid workbench shared by the album page and the all-tracks view: toolbar (filters | selection | actions,
 * with the side-panel toggle), the editable grid and the selection side panel. The pages own the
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
  filters,
  countLabel,
  view,
  onRunPipeline,
  pipelineTitle,
  checkRequest,
  focusRequest,
  forceColumns,
}: {
  tracks: TrackRow[];
  /** unfiltered data (selection pruning, known tag keys) */
  allTracks: TrackRow[];
  mode: GridMode;
  groupByAlbum?: boolean;
  showAlbumHeaders?: boolean;
  selection: ReadonlySet<number>;
  onSelectionChange: (next: Set<number>) => void;
  /** left toolbar zone: search / filter controls of the page */
  filters?: ReactNode;
  /** muted text next to the filters, e.g. "12 / 40 tracce" */
  countLabel?: ReactNode;
  /** grouping options of the "Vista" menu (all-tracks view only) */
  view?: { group: boolean; setGroup: (v: boolean) => void; headers: boolean; setHeaders: (v: boolean) => void };
  /** the primary "Esegui pipeline…" action; receives the selected ids (empty = the page's whole scope) */
  onRunPipeline: (selectedIds: number[]) => void;
  pipelineTitle?: (nSelected: number) => string;
  /** request for "Avvia verifica integrità" / "Avvia analisi" given the selected ids */
  checkRequest: (selectedIds: number[]) => { all?: boolean; album_ids?: number[]; track_ids?: number[] };
  /** a status item asked to edit one tag of the selection: open the panel and focus that field */
  focusRequest?: { tag: string; id: number } | null;
  /** columns the page wants visible right now (e.g. Integrity while filtering on its problems); not saved */
  forceColumns?: string[];
}) {
  const t = useT();
  const actions = useTrackActions();
  const [savedLayout, setLayout] = usePersistentState<GridLayout>(`flacflow.grid.layout.${mode}`, EMPTY_LAYOUT);
  const layout = useMemo<GridLayout>(
    () =>
      forceColumns && forceColumns.length > 0
        ? { ...savedLayout, hidden: savedLayout.hidden.filter((h) => !forceColumns.includes(h)), shown: [...new Set([...(savedLayout.shown ?? []), ...forceColumns])] }
        : savedLayout,
    [savedLayout, forceColumns],
  );
  const orderRef = useRef<number[]>([]);
  const [bulk, setBulk] = useState<{ spec: BulkSpec; selectedIds: number[]; visibleIds: number[] } | null>(null);
  const [menu, setMenu] = useState<{ kind: "tools" | "columns" | "add" | "view" | "controls"; anchor: Anchor } | null>(null);
  const integrity = useIntegrityCheck();
  const analysis = useAnalysisRun();
  const [lyricsOpen, setLyricsOpen] = useState(false);
  // side panel: inline on wide screens (state remembered), overlay drawer below 1440 px
  const wide = useMediaQuery("(min-width: 1440px)");
  const [panelOpen, setPanelOpen] = usePersistentState("flacflow.panelOpen", true);
  // null = never chosen: below 1440 px the panel opens on selection (it is a drawer there), on wide screens it is inline
  const [autoOpenChoice, setAutoOpen] = usePersistentState<boolean | null>("flacflow.panelAutoOpen", null);
  const autoOpen = autoOpenChoice ?? !wide;
  const [drawerOpen, setDrawerOpen] = useState(false);
  const open = wide ? panelOpen : drawerOpen;
  const setOpen = (v: boolean) => (wide ? setPanelOpen(v) : setDrawerOpen(v));
  const [moveIds, setMoveIds] = useState<number[] | null>(null);
  const [spectroId, setSpectroId] = useState<number | null>(null);
  const [mergeIds, setMergeIds] = useState<number[] | null>(null);
  const [newCol, setNewCol] = useState("");

  const knownKeys = useMemo(() => unionKeys(allTracks), [allTracks]);

  // optional: open the side panel as soon as something gets selected
  const hadSelection = useRef(false);
  useEffect(() => {
    if (autoOpen && selection.size > 0 && !hadSelection.current) {
      if (wide) setPanelOpen(true);
      else setDrawerOpen(true);
    }
    hadSelection.current = selection.size > 0;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection.size, autoOpen]);
  useEffect(() => {
    if (!focusRequest) return;
    if (wide) setPanelOpen(true);
    else setDrawerOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusRequest?.id]);
  useEffect(() => {
    if (!open || wide) return;
    const key = (e: KeyboardEvent) => e.key === "Escape" && !document.querySelector("dialog[open]") && setDrawerOpen(false);
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open, wide]);

  // drop selected ids that no longer exist (undo of a move, workspace changes...)
  useEffect(() => {
    const ids = new Set(allTracks.map((t) => t.id));
    const kept = [...selection].filter((id) => ids.has(id));
    if (kept.length !== selection.size) onSelectionChange(new Set(kept));
  }, [allTracks, selection, onSelectionChange]);

  const selectedOrdered = (): number[] => {
    const order = orderRef.current.length ? orderRef.current : tracks.map((t) => t.id);
    return order.filter((id) => selection.has(id));
  };
  const visibleOrdered = (): number[] => (orderRef.current.length ? orderRef.current : tracks.map((t) => t.id));
  const openBulk = (spec: BulkSpec) =>
    setBulk({ spec, selectedIds: selectedOrdered(), visibleIds: visibleOrdered() });

  const defs = defaultColumnIds(mode, knownKeys, layout.custom, !!groupByAlbum && showAlbumHeaders !== false);
  const order = orderedColumnIds(layout, defs.map((d) => d.id));
  const defById = new Map(defs.map((d) => [d.id, d]));

  const setHidden = (id: string, hidden: boolean) => setLayout({ ...withHidden(layout, id, hidden), order });
  const shift = (id: string, dir: -1 | 1) => {
    const i = order.indexOf(id);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= order.length) return;
    const next = [...order];
    [next[i], next[j]] = [next[j] as string, next[i] as string];
    setLayout({ ...layout, order: next });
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
      ...layout,
      order,
      custom: exists ? layout.custom : [...layout.custom, key],
      hidden: layout.hidden.filter((h) => h !== id),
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
  const sidePanel = <SelectionPanel tracks={allTracks} selection={selection} actions={actions} knownKeys={knownKeys} focusRequest={focusRequest ?? null} onSpectrogram={setSpectroId} onPlay={onPlay} />;
  const idsForRun = selectedOrdered();
  const menuAt = (kind: "tools" | "columns" | "add" | "view" | "controls") => (e: { currentTarget: Element }) =>
    setMenu({ kind, anchor: anchorOf(e.currentTarget) });

  return (
    <div className="space-y-3">
      {/* three fixed zones: filters | selection | actions */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2" data-testid="grid-toolbar">
        <div className="flex min-w-0 basis-full flex-wrap items-center gap-2 min-[1700px]:flex-1 min-[1700px]:basis-0" data-zone="filters">
          {filters}
          <Button icon={Eye} data-testid="view-button" aria-haspopup="menu" onClick={menuAt("view")}>
            {t("workspace.view")} <ChevronDown size={14} aria-hidden />
          </Button>
          {countLabel && (
            <span className="whitespace-nowrap text-xs text-zinc-500 dark:text-zinc-400" data-testid="track-count">
              {countLabel}
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2 text-sm" data-zone="selection">
          <span className="min-w-[6.5rem] text-right tabular-nums" data-testid="selection-count">
            {t("count.selectedF", { n: nSel })}
          </span>
          {/* constant on purpose: a toolbar that re-wraps on selection would shift the grid under the cursor */}
          <Button size="sm" icon={X} disabled={nSel === 0} onClick={() => onSelectionChange(new Set())}>
            {t("workspace.deselect")}
          </Button>
        </div>
        <div className="ml-auto flex shrink-0 flex-wrap items-center gap-2" data-zone="actions">
          <Button icon={Wrench} data-testid="tools-button" aria-haspopup="menu" onClick={menuAt("tools")}>
            {t("workspace.actions")} <ChevronDown size={14} aria-hidden />
          </Button>
          <Button icon={Columns3} data-testid="columns-button" aria-haspopup="menu" onClick={menuAt("columns")}>
            {t("workspace.columns")} <ChevronDown size={14} aria-hidden />
          </Button>
          <Button icon={ShieldCheck} data-testid="controls-button" aria-haspopup="menu" onClick={menuAt("controls")}>
            {t("workspace.controls")} <ChevronDown size={14} aria-hidden />
          </Button>
          <Button
            variant="primary"
            icon={Play}
            data-testid="run-pipeline"
            onClick={() => onRunPipeline(idsForRun)}
            title={pipelineTitle?.(nSel)}
          >
            {t("common.runPipeline2")}
          </Button>
          <Button
            variant={open ? "secondary" : "ghost"}
            icon={PanelRight}
            iconOnly
            label={open ? t("workspace.closeTheSide") : t("workspace.openTheSide")}
            aria-pressed={open}
            data-testid="panel-toggle"
            onClick={() => setOpen(!open)}
          />
        </div>
      </div>

      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <TrackGrid
            tracks={tracks}
            mode={mode}
            groupByAlbum={groupByAlbum}
            showAlbumHeaders={showAlbumHeaders}
            selection={selection}
            onSelectionChange={onSelectionChange}
            actions={actions}
            layout={layout}
            onLayoutChange={setLayout}
            onColumnAction={(action, tagKey) => openBulk({ action, tagKey })}
            onRowAction={(a) => a === "move" && setMoveIds(selectedOrdered())}
            onSpectrogram={setSpectroId}
            onPlay={onPlay}
            onOrder={(ids) => {
              orderRef.current = ids;
            }}
          />
        </div>
        {wide && open && (
          <aside className="w-96 shrink-0" aria-label={t("workspace.selectionPanel")} data-testid="side-aside">
            {sidePanel}
          </aside>
        )}
      </div>
      {!wide && open && (
        <aside
          className="fixed bottom-[var(--player-h,0px)] right-0 top-14 z-20 w-[min(26rem,100vw)] overflow-auto border-l border-zinc-200 bg-zinc-50 p-3 pt-10 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950"
          aria-label={t("workspace.selectionPanel")}
          data-testid="side-drawer"
        >
          <Button className="absolute right-3 top-2" size="sm" icon={X} onClick={() => setDrawerOpen(false)}>
            {t("common.close")}
          </Button>
          {sidePanel}
        </aside>
      )}

      <SpectrogramDialog track={allTracks.find((t) => t.id === spectroId) ?? null} onClose={() => setSpectroId(null)} onPlay={onPlay} />

      {menu?.kind === "tools" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="min-w-64 py-1" label={t("workspace.actions")}>
          <MenuHeading>{nSel > 0 ? t("workspace.onTracksSelectedN", { n: nSel }) : t("workspace.onAllVisible")}</MenuHeading>
          {(
            [
              ["renumber", t("workspace.renumberTracks")],
              ["from_filename", t("workspace.tagsFromFile")],
              ["case", t("workspace.changeCase")],
              ["totals", t("workspace.computeTotals")],
            ] as const
          ).map(([action, text]) => (
            <MenuItem
              key={action}
              onClick={() => {
                setMenu(null);
                openBulk({ action });
              }}
            >
              {text}
            </MenuItem>
          ))}
          <MenuSep />
          <MenuHeading>{t("common.album")}</MenuHeading>
          <MenuItem
            disabled={nSel === 0}
            onClick={() => {
              setMenu(null);
              setMoveIds(selectedOrdered());
            }}
          >
            {t("workspace.moveTracks")}
          </MenuItem>
          <MenuItem
            onClick={() => {
              setMenu(null);
              setMergeIds(albumIdsOfSelection());
            }}
          >
            {t("workspace.mergeAlbums2")}
          </MenuItem>
          <MenuSep />
          <MenuItem
            onClick={() => {
              setMenu(null);
              setLyricsOpen(true);
            }}
          >
            <Mic2 size={14} aria-hidden /> {t("lyrics.menu")}
          </MenuItem>
        </Popover>
      )}

      {menu?.kind === "columns" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="w-64 py-1" label={t("workspace.columns")}>
          {order.map((id) => {
            const d = defById.get(id);
            const hidden = isColumnHidden(layout, id, isMultiDisc(tracks));
            return (
              <div key={id} className="flex items-center gap-2 px-3 py-1">
                <label className="flex min-w-0 flex-1 items-center gap-2">
                  <input type="checkbox" checked={!hidden} onChange={(e) => setHidden(id, !e.target.checked)} />
                  <span className="truncate">{columnLabel(id, d?.key)}</span>
                </label>
                <Button variant="ghost" size="sm" iconOnly icon={ArrowUp} label={t("workspace.moveLeftNamed", { name: columnLabel(id, d?.key) })} onClick={() => shift(id, -1)} />
                <Button variant="ghost" size="sm" iconOnly icon={ArrowDown} label={t("workspace.moveRightNamed", { name: columnLabel(id, d?.key) })} onClick={() => shift(id, 1)} />
              </div>
            );
          })}
          <MenuSep />
          <MenuItem onClick={() => setMenu({ kind: "add", anchor: menu.anchor })}>{t("workspace.addColumn")}</MenuItem>
          <MenuItem
            disabled={!layout.widths || Object.keys(layout.widths).length === 0}
            onClick={() => {
              const { widths: _w, ...rest } = layout;
              setLayout(rest);
              setMenu(null);
            }}
          >
            {t("workspace.resetWidths")}
          </MenuItem>
          <MenuItem onClick={() => setLayout(EMPTY_LAYOUT)}>{t("common.defaults")}</MenuItem>
        </Popover>
      )}

      {menu?.kind === "view" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="w-64 py-1" label={t("workspace.view")}>
          {view && (
            <>
              <MenuHeading>{t("workspace.grouping")}</MenuHeading>
              <label className="flex items-center gap-2 px-3 py-1.5">
                <input type="checkbox" checked={view.group} onChange={(e) => view.setGroup(e.target.checked)} />
                {t("workspace.groupByAlbum")}
              </label>
              <label className={`flex items-center gap-2 px-3 py-1.5 ${view.group ? "" : "opacity-50"}`}>
                <input type="checkbox" checked={view.headers} disabled={!view.group} onChange={(e) => view.setHeaders(e.target.checked)} />
                {t("workspace.showAlbumHeaders")}
              </label>
              <MenuSep />
            </>
          )}
          <MenuHeading>{t("workspace.sidePanel")}</MenuHeading>
          <label className="flex items-center gap-2 px-3 py-1.5">
            <input type="checkbox" checked={autoOpen} onChange={(e) => setAutoOpen(e.target.checked)} />
            {t("workspace.openWhenYou")}
          </label>
        </Popover>
      )}

      {menu?.kind === "controls" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="min-w-72 py-1" label={t("workspace.controls")}>
          <MenuHeading>{nSel > 0 ? t("workspace.onTracksSelectedN", { n: nSel }) : t("workspace.onTheWhole")}</MenuHeading>
          <MenuItem
            onClick={() => {
              setMenu(null);
              integrity.mutate(checkRequest(idsForRun));
            }}
          >
            <ShieldCheck size={14} aria-hidden /> {t("common.startIntegrityCheck")}
          </MenuItem>
          <MenuItem
            onClick={() => {
              setMenu(null);
              analysis.mutate(checkRequest(idsForRun));
            }}
          >
            <AudioLines size={14} aria-hidden /> {t("common.startAnalysis")}
          </MenuItem>
          <p className="max-w-72 px-3 py-1 text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.readOnlyThe")}</p>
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

      <BulkDialog
        spec={bulk?.spec ?? null}
        selectedIds={bulk?.selectedIds ?? []}
        visibleIds={bulk?.visibleIds ?? []}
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
      <MergeDialog open={mergeIds !== null} initialIds={mergeIds ?? []} actions={actions} onClose={() => setMergeIds(null)} />
      <LyricsDialog
        open={lyricsOpen}
        onClose={() => setLyricsOpen(false)}
        albumIds={checkRequest([]).album_ids}
        albumLabel={t("lyrics.scopeThisAlbum")}
        trackIds={nSel > 0 ? idsForRun : undefined}
      />
    </div>
  );
}

import { createPortal } from "react-dom";
import { useNavigate } from "@tanstack/react-router";
import { ArrowRight, Check, ChevronDown, PanelRight, Play, Wrench, X } from "lucide-react";
import { type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { AlbumSummary, TrackRow } from "../api/types";
import { hasCjk, INTL_BASES } from "../grid/intl";
import { isTextEntry, lookup, unionKeys } from "../grid/tags";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { useIntegrityCheck } from "../hooks/useIntegrity";
import { useTrackActions } from "../hooks/useTrackActions";
import { useT } from "../i18n";
import { MergeDialog, MoveDialog } from "./AlbumDialogs";
import { BulkDialog, type BulkSpec } from "./BulkDialog";
import { useWorkspaceCommands } from "../hooks/useCommands";
import { LyricsDialog } from "./LyricsDialog";
import { AdvancedTools } from "./AdvancedTools";
import { MenuItem, anchorOf, type Anchor } from "./Popover";
import { SHORTCUTS_EVENT } from "./ShortcutSheet";
import { Button } from "./ui/Button";

/** «● n changed»: how many tracks (or albums) have at least one tag different from the file; nothing when zero. */
export function ChangedLegend({ n }: { n: number }) {
  const t = useT();
  if (n <= 0) return null;
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-xs text-indigo-700 dark:text-indigo-300" title={t("workspace.changedLegendHint")} data-testid="changed-legend">
      <span aria-hidden className="inline-block h-2 w-2 rounded-full bg-indigo-500" />
      {t("workspace.changedN", { n })}
    </span>
  );
}

export interface CheckRequest {
  all?: boolean;
  album_ids?: number[];
  track_ids?: number[];
}

/** Shared selection actions. Transforms default to visible rows in grids, whereas rules and
 * checks default to the full scope. Explicit selections include rows hidden by filters. */
export function WorkspaceActionBar({
  idle,
  trailing,
  selectionLabel,
  nSelected,
  onClear,
  selectionExtra,
  onOpenPanel,
  allTracks,
  selectedTrackIds,
  visibleTrackIds,
  selectedAlbumIds,
  onMergeDone,
  onGroupAlbums,
  actionsHeading,
  controlsHeading,
  checkRequest,
  lyrics,
  onRunPipeline,
  rulesLabel,
  autoOpen,
  onShowHint,
  tracksReady = true,
  album, mode, onQualityReport, onSpectrogram,
  hiddenTrackIds, onVisibleOnly, rulesTrackIds,
}: {
  /** left part while nothing is selected: filters, count, legend */
  idle: ReactNode;
  /** right part, always there: columns, the edit panel toggle */
  trailing?: ReactNode;
  /** "3 tracks selected" */
  selectionLabel: string;
  nSelected: number;
  onClear: () => void;
  /** page-specific extras in the selection bar (e.g. "Assign provider…") */
  selectionExtra?: ReactNode;
  /** "Edit in the panel →" (views with a side panel) */
  onOpenPanel?: () => void;
  /** every track of the page scope (known tag keys for the bulk dialogs) */
  allTracks: TrackRow[];
  /** tracks the track actions apply to when something is selected (display order) */
  selectedTrackIds: () => number[];
  /** tracks the track actions apply to when nothing is selected: the whole page scope */
  visibleTrackIds: () => number[];
  /** albums "Merge albums…" starts with */
  selectedAlbumIds: () => number[];
  onMergeDone?: () => void;
  onGroupAlbums?: () => void;
  actionsHeading: string;
  controlsHeading: string;
  checkRequest: () => CheckRequest;
  lyrics: { albumIds?: number[]; albumLabel?: string; trackIds?: number[] };
  /** opens the rules dialog for the current selection */
  onRunPipeline: () => void;
  /** label of the selection bar's "Apply rules to n" */
  rulesLabel: string;
  /** "Open the panel on selection" option of the help menu (views with a side panel) */
  autoOpen?: { value: boolean; set: (v: boolean) => void };
  /** "How to edit" of the help menu (views with the hint bar) */
  onShowHint?: () => void;
  /** false while the tracks the actions need are still loading: Tag tools waits instead of running on nothing */
  tracksReady?: boolean;
  album?: AlbumSummary;
  mode?: "all" | "album";
  onQualityReport?: () => void;
  onSpectrogram?: (id: number) => void;
  hiddenTrackIds?: ReadonlySet<number>;
  onVisibleOnly?: () => void;
  rulesTrackIds?: number[];
}) {
  const t = useT();
  const actions = useTrackActions();
  const integrity = useIntegrityCheck();
  const analysis = useAnalysisRun();
  const [menu, setMenu] = useState<{ kind: "tools" | "more"; anchor: Anchor } | null>(null);
  const [bulk, setBulk] = useState<{ spec: BulkSpec; selectedIds: number[]; visibleIds: number[] } | null>(null);
  const [moveIds, setMoveIds] = useState<number[] | null>(null);
  const [mergeIds, setMergeIds] = useState<number[] | null>(null);
  const [lyricsOpen, setLyricsOpen] = useState(false);
  const knownKeys = useMemo(() => unionKeys(allTracks), [allTracks]);
  const navigate = useNavigate();
  const picked = selectedAlbumIds();
  const ids = picked.length ? picked : [...new Set(allTracks.map(track => track.album_id))];
  const singleAlbum = ids.length === 1 ? ids[0]! : null;
  const reviewAlbum = mode === "all" ? null : singleAlbum;
  const intl = singleAlbum !== null && allTracks.some(track =>
    track.album_id === singleAlbum && INTL_BASES.some(base => (lookup(track.tags, base) ?? []).some(hasCjk))
  ) ? singleAlbum : null;
  // Keep the command palette's existing standalone reviews available for one album.
  useWorkspaceCommands(onRunPipeline, singleAlbum, intl);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const target = mode === "album" ? document.getElementById("album-advanced-slot") : null;
    if (target !== slot) setSlot(target);
  });
  const selected = selectedTrackIds();
  const hidden = (ids: number[]) => hiddenTrackIds?.size ? ids.filter(id => hiddenTrackIds.has(id)).length : 0;
  const selectedHidden = hidden(selected);
  const scope = (ids: number[]) => {
    const count = hidden(ids);
    return t("count.track", { n: ids.length }) + (count ? " · " + t("advanced.hidden", { n: count }) : "");
  };
  const full = nSelected ? selected : allTracks.map(track => track.id);
  const rules = rulesTrackIds ?? full;
  const transform = nSelected ? selected : visibleTrackIds();
  const describe = (heading: string, targets: number[]) => {
    if (mode && nSelected && targets.length === selected.length) {
      return heading + (selectedHidden ? " · " + t("advanced.hidden", { n: selectedHidden }) : "");
    }
    return heading + " · " + scope(targets);
  };
  const review = (panel: string, validate = false) => {
    setMenu(null);
    if (reviewAlbum !== null) void navigate({
      to: "/album/$albumId", params: { albumId: String(reviewAlbum) },
      search: { review: panel, ...(validate ? { mode: "validate" } : {}) },
    });
  };

  // Esc deselects (the grid handles it itself while it has the focus; this covers the rest of the page)
  useEffect(() => {
    if (nSelected === 0) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (isTextEntry(e.target) || document.querySelector("dialog[open], [role=menu]")) return;
      if ((e.target as HTMLElement | null)?.matches?.('[data-testid="track-grid"]')) return;
      onClear();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nSelected, onClear]);

  const menuAt = (kind: "tools" | "more") => (e: { currentTarget: Element }) => setMenu({ kind, anchor: anchorOf(e.currentTarget) });
  const openBulk = (spec: BulkSpec) => setBulk({ spec, selectedIds: selectedTrackIds(), visibleIds: visibleTrackIds() });
  const selecting = nSelected > 0;
  const hasGrid = !!onOpenPanel;
  const bar = useRef<HTMLDivElement>(null);
  // The filters can take several lines in All tracks. A shorter selection bar would
  // move a different track under the pointer between the clicks of a double click.
  useLayoutEffect(() => {
    const el = bar.current;
    if (!el || !hasGrid || selecting) return;
    const measure = () => el.style.setProperty("--idle-height", `${el.offsetHeight}px`);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [selecting, hasGrid]);

  const toolsButton = (
    <Button size="sm" data-testid="tools-button" aria-haspopup="menu" aria-expanded={menu?.kind === "tools"} disabled={!tracksReady || !transform.length} title={tracksReady ? undefined : t("common.loading")} onClick={menuAt("tools")}>
      {t("workspace.tagTools")} <ChevronDown size={14} aria-hidden />
    </Button>
  );
  const moreButton = (
    <Button icon={Wrench} title={t("workspace.more")} aria-label={t("workspace.more")} data-testid="more-button" aria-haspopup="menu" aria-expanded={menu?.kind === "more"} onClick={menuAt("more")}>
      <span className={mode === "all" && selecting ? "max-xl:hidden" : ""}>{t("workspace.more")}</span> <ChevronDown size={14} aria-hidden />
    </Button>
  );

  return (
    <>
      <div ref={bar} style={selecting ? { minHeight: "var(--idle-height, 3rem)" } : undefined} className="flex min-h-12 flex-wrap items-center gap-x-4 gap-y-2" data-testid="action-bar" data-selecting={selecting ? "1" : undefined}>
        {selecting ? (
          <div
            style={hasGrid ? { maxHeight: "var(--idle-height)", overflowY: "auto" } : undefined}
            className="flex min-h-12 min-w-0 flex-1 flex-wrap items-center gap-2 rounded-lg bg-indigo-50 px-2 py-1 text-sm ring-1 ring-indigo-200 dark:bg-indigo-950/40 dark:ring-indigo-900"
            data-zone="selection"
          >
            <Button size="sm" variant="ghost" iconOnly icon={X} label={t("workspace.deselect")} onClick={onClear} data-testid="deselect" />
            <span className="whitespace-nowrap font-medium tabular-nums" data-testid="selection-count">
              {selectionLabel}
            </span>
            {selectedHidden > 0 && <>
              <span className="text-xs" data-testid="hidden-selection">{t("advanced.hidden", { n: selectedHidden })}</span>
              {onVisibleOnly && <Button size="sm" onClick={onVisibleOnly} data-testid="selection-visible">{t("advanced.visibleOnly")}</Button>}
            </>}
            {mode === "all" && singleAlbum !== null && <Button size="sm" data-testid="selection-album" onClick={() =>
              void navigate({ to: "/album/$albumId", params: { albumId: String(singleAlbum) } })
            }>{t("export.openAlbum")}</Button>}
            <span aria-hidden className="h-5 w-px bg-indigo-200 dark:bg-indigo-800" />
            {onOpenPanel && (
              <Button size="sm" data-testid="selection-edit" onClick={onOpenPanel}>
                {t("workspace.editInPanel")} <ArrowRight size={14} aria-hidden />
              </Button>
            )}
            {toolsButton}
            {selectionExtra}
            {/* Move is also in Advanced tools. Avoid wrapping between the two clicks of a cell edit. */}
            <Button size="sm" className={onOpenPanel ? "max-xl:!hidden" : ""} data-testid="selection-move" onClick={() => setMoveIds(selectedTrackIds())}>
              {t("workspace.moveToAlbum")}
            </Button>
            <Button size="sm" icon={Play} data-testid="selection-rules" disabled={!rules.length} onClick={onRunPipeline}>
              {rulesLabel}
            </Button>
          </div>
        ) : (
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-2" data-zone="idle">
            {idle}
          </div>
        )}
        <div className="ml-auto flex max-w-full flex-wrap items-center gap-2" data-zone="trailing">
          {slot ? createPortal(moreButton, slot) : moreButton}
          {trailing}
        </div>
      </div>

      {menu && (
        <AdvancedTools
          anchor={menu.anchor} quick={menu.kind === "tools"} close={() => setMenu(null)}
          album={album} albumId={reviewAlbum}
          albumScope={t("workspace.onThisAlbum") + " · " + scope(allTracks.filter(track => track.album_id === reviewAlbum).map(track => track.id))}
          tagsScope={describe(actionsHeading, transform)}
          controlsScope={describe(controlsHeading, full)}
          rulesScope={describe(rules.length < full.length ? t("advanced.eligible") : controlsHeading, rules)}
          canTransform={tracksReady && transform.length > 0}
          run={rules.length ? onRunPipeline : undefined}
          bulk={openBulk}
          check={() => integrity.mutate(checkRequest())}
          analyze={() => analysis.mutate(checkRequest())}
          report={onQualityReport}
          spectrum={selected.length === 1 && onSpectrogram ? () => onSpectrogram(selected[0]!) : undefined}
          move={selected.length ? () => setMoveIds(selected) : undefined}
          group={onGroupAlbums}
          merge={() => setMergeIds(selectedAlbumIds())}
          lyrics={() => setLyricsOpen(true)}
          manual={<>
            <MenuItem data-testid="album-artists-menu" onClick={() => review("artists")}>{t("credits.menu")}</MenuItem>
            <MenuItem onClick={() => review("online_fill")}>{t("onlineFill.title")}</MenuItem>
            <MenuItem data-testid="online-validate-menu" onClick={() => review("online_fill", true)}>{t("onlineFill.validateMenu")}</MenuItem>
            {intl !== null && <MenuItem data-testid="intl-titles-menu" onClick={() => review("intl_titles")}>{t("intlReview.menu")}</MenuItem>}
          </>}
          preferences={<>
            {autoOpen && (
              <MenuItem
                data-testid="auto-open-panel"
                onClick={() => {
                  autoOpen.set(!autoOpen.value);
                  setMenu(null);
                }}
              >
                <span className="flex items-center gap-2">
                  <span className="inline-flex w-4 justify-center" aria-hidden>
                    {autoOpen.value && <Check size={14} />}
                  </span>
                  <PanelRight size={14} aria-hidden /> {t("workspace.openWhenYou")}
                </span>
              </MenuItem>
            )}
            {onShowHint && (
              <MenuItem
                data-testid="how-to-edit"
                onClick={() => {
                  setMenu(null);
                  onShowHint();
                }}
              >
                {t("workspace.howToEdit")}
              </MenuItem>
            )}
            <MenuItem
              data-testid="menu-shortcuts"
              onClick={() => {
                setMenu(null);
                window.dispatchEvent(new Event(SHORTCUTS_EVENT));
              }}
            >
              {t("common.keyboardShortcuts")}
            </MenuItem>
          </>}
        />
      )}

      <BulkDialog
        spec={bulk?.spec ?? null}
        selectedIds={bulk?.selectedIds ?? []}
        visibleIds={bulk?.visibleIds ?? []}
        hiddenTrackIds={hiddenTrackIds}
        wholeWorkspace={mode === undefined}
        keys={[...new Set(["TITLE", "ARTIST", "ALBUM", "ALBUMARTIST", ...knownKeys])]}
        actions={actions}
        onClose={() => setBulk(null)}
      />
      <MoveDialog open={moveIds !== null} trackIds={moveIds ?? []} actions={actions} onClose={() => setMoveIds(null)} />
      <MergeDialog open={mergeIds !== null} initialIds={mergeIds ?? []} actions={actions} onClose={() => setMergeIds(null)} onDone={onMergeDone} />
      <LyricsDialog open={lyricsOpen} onClose={() => setLyricsOpen(false)} albumIds={lyrics.albumIds} albumLabel={lyrics.albumLabel} trackIds={lyrics.trackIds} />
    </>
  );
}

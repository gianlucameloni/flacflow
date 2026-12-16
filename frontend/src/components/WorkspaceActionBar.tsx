import { useNavigate } from "@tanstack/react-router";
import { ArrowRight, AudioLines, Check, ChevronDown, CloudDownload, Languages, Mic2, MoreHorizontal, PanelRight, Play, ShieldCheck, Wrench, X } from "lucide-react";
import { type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { TrackRow } from "../api/types";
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
import { MenuHeading, MenuItem, MenuSep, Popover, anchorOf, type Anchor } from "./Popover";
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

/**
 * The one toolbar row of the Workspace views and its contextual selection bar (DESIGN 18.11). Nothing selected:
 * `idle` (filter, count) on the left, "Tag tools ▾" and "⋯" then `trailing` (columns, edit panel) on the right.
 * With a selection the left part turns into the selection bar (same row, same height): ✕, the count, "Edit in
 * the panel →", "Tag tools ▾", "Move to another album…", "Apply rules to n", "⋯". The pages own the selection and tell
 * the bar what the selection and the whole page scope are; the bar owns the menus and the dialogs they open.
 * Scope rule everywhere: the selection, else the whole page.
 */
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
  /** "Open the panel on selection" option of the ⋯ menu (views with a side panel) */
  autoOpen?: { value: boolean; set: (v: boolean) => void };
  /** "How to edit" of the ⋯ menu (views with the hint bar) */
  onShowHint?: () => void;
  /** false while the tracks the actions need are still loading: Tag tools waits instead of running on nothing */
  tracksReady?: boolean;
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
  // «International titles…»: the one album of the scope (the selection, else the page) with CJK text, dismissed suggestion or not
  const intlAlbumId = (): number | null => {
    const picked = selectedAlbumIds();
    const ids = picked.length > 0 ? picked : [...new Set(allTracks.map((x) => x.album_id))];
    const only = ids.length === 1 ? ids[0] : undefined;
    const cjk = only !== undefined && allTracks.some((x) => x.album_id === only && INTL_BASES.some((b) => (lookup(x.tags, b) ?? []).some(hasCjk)));
    return cjk ? (only as number) : null;
  };

  // «Check against online databases»: the one album of the scope (the selection, else the page)
  const onlineAlbumId = (): number | null => {
    const picked = selectedAlbumIds();
    const ids = picked.length > 0 ? picked : [...new Set(allTracks.map((x) => x.album_id))];
    return ids.length === 1 ? (ids[0] as number) : null;
  };

  useWorkspaceCommands(onRunPipeline, onlineAlbumId(), intlAlbumId());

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
    <Button icon={Wrench} data-testid="tools-button" aria-haspopup="menu" disabled={!tracksReady} title={tracksReady ? undefined : t("common.loading")} onClick={menuAt("tools")}>
      {t("workspace.tagTools")} <ChevronDown size={14} aria-hidden />
    </Button>
  );
  const moreButton = (
    <Button iconOnly icon={MoreHorizontal} label={t("workspace.more")} data-testid="more-button" aria-haspopup="menu" onClick={menuAt("more")} />
  );

  return (
    <>
      <div ref={bar} style={selecting ? { minHeight: "var(--idle-height, 3rem)" } : undefined} className="flex min-h-12 flex-wrap items-center gap-x-4 gap-y-2" data-testid="action-bar" data-selecting={selecting ? "1" : undefined}>
        {selecting ? (
          <div
            className="flex min-h-12 min-w-0 flex-1 flex-wrap items-center gap-2 rounded-lg bg-indigo-50 px-2 py-1 text-sm ring-1 ring-indigo-200 dark:bg-indigo-950/40 dark:ring-indigo-900"
            data-zone="selection"
          >
            <Button size="sm" variant="ghost" iconOnly icon={X} label={t("workspace.deselect")} onClick={onClear} data-testid="deselect" />
            <span className="whitespace-nowrap font-medium tabular-nums" data-testid="selection-count">
              {selectionLabel}
            </span>
            <span aria-hidden className="h-5 w-px bg-indigo-200 dark:bg-indigo-800" />
            {onOpenPanel && (
              <Button size="sm" data-testid="selection-edit" onClick={onOpenPanel}>
                {t("workspace.editInPanel")} <ArrowRight size={14} aria-hidden />
              </Button>
            )}
            {toolsButton}
            {selectionExtra}
            {/* Move is also in More. Avoid wrapping between the two clicks of a cell edit. */}
            <Button size="sm" className={onOpenPanel ? "max-xl:!hidden" : ""} data-testid="selection-move" onClick={() => setMoveIds(selectedTrackIds())}>
              {t("workspace.moveToAlbum")}
            </Button>
            <Button size="sm" icon={Play} data-testid="selection-rules" onClick={onRunPipeline}>
              {rulesLabel}
            </Button>
            {moreButton}
          </div>
        ) : (
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-2" data-zone="idle">
            {idle}
          </div>
        )}
        <div className="ml-auto flex max-w-full flex-wrap items-center gap-2" data-zone="trailing">
          {!selecting && (
            <>
              {toolsButton}
              {moreButton}
            </>
          )}
          {trailing}
        </div>
      </div>

      {menu?.kind === "tools" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="min-w-64 py-1" label={t("workspace.tagTools")}>
          <MenuHeading>{actionsHeading}</MenuHeading>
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
          <MenuItem
            onClick={() => {
              setMenu(null);
              openBulk({ action: "find_replace" });
            }}
          >
            {t("workspace.findAndReplace")}
          </MenuItem>
          <MenuItem
            onClick={() => {
              setMenu(null);
              openBulk({ action: "set_value" });
            }}
          >
            {t("workspace.setValue")}
          </MenuItem>
        </Popover>
      )}

      {menu?.kind === "more" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="min-w-72 py-1" label={t("workspace.more")}>
          <MenuHeading>{controlsHeading}</MenuHeading>
          <MenuItem
            onClick={() => {
              setMenu(null);
              integrity.mutate(checkRequest());
            }}
          >
            <ShieldCheck size={14} aria-hidden /> {t("common.startIntegrityCheck")}
          </MenuItem>
          <MenuItem
            onClick={() => {
              setMenu(null);
              analysis.mutate(checkRequest());
            }}
          >
            <AudioLines size={14} aria-hidden /> {t("common.startAnalysis")}
          </MenuItem>
          <p className="max-w-72 px-3 py-1 text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.readOnlyThe")}</p>
          <MenuSep />
          <MenuHeading>{t("common.album")}</MenuHeading>
          <MenuItem
            data-testid="merge-albums"
            onClick={() => {
              setMenu(null);
              setMergeIds(selectedAlbumIds());
            }}
          >
            {t("workspace.mergeAlbums2")}
          </MenuItem>
          {onGroupAlbums && (
            <MenuItem onClick={() => { setMenu(null); onGroupAlbums(); }}>
              {t("albumGrouping.menu")}
            </MenuItem>
          )}
          <MenuItem
            disabled={nSelected === 0}
            onClick={() => {
              setMenu(null);
              setMoveIds(selectedTrackIds());
            }}
          >
            {t("workspace.moveTracks")}
          </MenuItem>
          {(() => {
            const id = intlAlbumId();
            return id === null ? null : (
              <MenuItem
                data-testid="intl-titles-menu"
                onClick={() => {
                  setMenu(null);
                  void navigate({ to: "/album/$albumId", params: { albumId: String(id) }, search: { review: "intl_titles" } });
                }}
              >
                <Languages size={14} aria-hidden /> {t("intlReview.menu")}
              </MenuItem>
            );
          })()}
          {(() => {
            const id = onlineAlbumId();
            return id === null ? null : (
              <>
                <MenuItem data-testid="album-artists-menu" onClick={() => {
                  setMenu(null);
                  void navigate({ to: "/album/$albumId", params: { albumId: String(id) }, search: { review: "artists" } });
                }}>{t("credits.menu")}</MenuItem>
                <MenuItem
                  data-testid="online-validate-menu"
                  onClick={() => {
                    setMenu(null);
                    void navigate({ to: "/album/$albumId", params: { albumId: String(id) }, search: { review: "online_fill", mode: "validate" } });
                  }}
                >
                  <CloudDownload size={14} aria-hidden /> {t("onlineFill.validateMenu")}
                </MenuItem>
              </>
            );
          })()}
          <MenuItem
            onClick={() => {
              setMenu(null);
              setLyricsOpen(true);
            }}
          >
            <Mic2 size={14} aria-hidden /> {t("lyrics.menu")}
          </MenuItem>
          <MenuSep />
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
      <MoveDialog open={moveIds !== null} trackIds={moveIds ?? []} actions={actions} onClose={() => setMoveIds(null)} />
      <MergeDialog open={mergeIds !== null} initialIds={mergeIds ?? []} actions={actions} onClose={() => setMergeIds(null)} onDone={onMergeDone} />
      <LyricsDialog open={lyricsOpen} onClose={() => setLyricsOpen(false)} albumIds={lyrics.albumIds} albumLabel={lyrics.albumLabel} trackIds={lyrics.trackIds} />
    </>
  );
}

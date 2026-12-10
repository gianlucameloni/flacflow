import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowRight, AudioLines, ChevronDown, Languages, Mic2, Play, ShieldCheck, Wrench, X } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { api } from "../api/client";
import type { TrackRow } from "../api/types";
import { hasCjk, INTL_BASES } from "../grid/intl";
import { lookup, unionKeys } from "../grid/tags";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { useIntegrityCheck } from "../hooks/useIntegrity";
import { useTrackActions } from "../hooks/useTrackActions";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";
import { MergeDialog, MoveDialog } from "./AlbumDialogs";
import { BulkDialog, type BulkSpec } from "./BulkDialog";
import { LyricsDialog } from "./LyricsDialog";
import { MenuHeading, MenuItem, MenuSep, Popover, anchorOf, type Anchor } from "./Popover";
import { isBlocked } from "./statusModel";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

export interface CheckRequest {
  all?: boolean;
  album_ids?: number[];
  track_ids?: number[];
}

/**
 * The one action bar of the Workspace views (DESIGN 18.5): selection | Actions, Checks | Run pipeline, Go to export.
 * The pages own the selection and tell the bar what the selection and the whole page scope are; the bar owns the
 * menus, the dialogs they open and the workflow buttons. Scope rule everywhere: the selection, else the whole page.
 */
export function WorkspaceActionBar({
  selectionLabel,
  nSelected,
  onClear,
  selectionExtra,
  allTracks,
  selectedTrackIds,
  visibleTrackIds,
  selectedAlbumIds,
  onMergeDone,
  actionsHeading,
  controlsHeading,
  checkRequest,
  lyrics,
  onRunPipeline,
  pipelineTitle,
  tracksReady = true,
}: {
  /** "3 selected" */
  selectionLabel: string;
  nSelected: number;
  onClear: () => void;
  /** page-specific extras next to the selection (e.g. "Assign provider…") */
  selectionExtra?: ReactNode;
  /** every track of the page scope (known tag keys for the bulk dialogs) */
  allTracks: TrackRow[];
  /** tracks the track actions apply to when something is selected (display order) */
  selectedTrackIds: () => number[];
  /** tracks the track actions apply to when nothing is selected: the whole page scope */
  visibleTrackIds: () => number[];
  /** albums "Merge albums…" starts with */
  selectedAlbumIds: () => number[];
  onMergeDone?: () => void;
  actionsHeading: string;
  controlsHeading: string;
  checkRequest: () => CheckRequest;
  lyrics: { albumIds?: number[]; albumLabel?: string; trackIds?: number[] };
  /** opens the pipeline dialog for the current scope (selection, else the whole page scope) */
  onRunPipeline: () => void;
  /** tooltip describing the pipeline scope */
  pipelineTitle: string;
  /** false while the tracks the actions need are still loading: Actions waits instead of running on nothing */
  tracksReady?: boolean;
}) {
  const t = useT();
  const actions = useTrackActions();
  const integrity = useIntegrityCheck();
  const analysis = useAnalysisRun();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const [menu, setMenu] = useState<{ kind: "tools" | "controls"; anchor: Anchor } | null>(null);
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

  // the primary button follows the workflow: pipeline while some album never ran it, then the export
  const list = albums.data ?? [];
  const pending = list.filter((a) => a.pipeline_pending);
  const blocked = list.filter(isBlocked);
  const ready = list.length - blocked.length;
  const stage: "pipeline" | "export" = pending.length > 0 ? "pipeline" : "export";
  const exportLabel =
    blocked.length > 0 && stage === "export"
      ? t("workspace.exportReadyN", { n: ready })
      : stage === "export" && list.length > 0
        ? t("workspace.goToExportReady", { n: ready })
        : t("workspace.goToExport");
  const menuAt = (kind: "tools" | "controls") => (e: { currentTarget: Element }) => setMenu({ kind, anchor: anchorOf(e.currentTarget) });
  const openBulk = (spec: BulkSpec) => setBulk({ spec, selectedIds: selectedTrackIds(), visibleIds: visibleTrackIds() });
  const pipelineTip = pending.length > 0 ? `${pipelineTitle} — ${t("workspace.pendingHint", { n: pending.length })}` : pipelineTitle;

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2" data-testid="action-bar">
        <div className="flex shrink-0 flex-wrap items-center gap-2 text-sm" data-zone="selection">
          <span className="min-w-[6.5rem] tabular-nums" data-testid="selection-count">
            {selectionLabel}
          </span>
          {/* constant on purpose: a toolbar that re-wraps on selection would shift the content under the cursor */}
          <Button size="sm" icon={X} disabled={nSelected === 0} onClick={onClear} data-testid="deselect">
            {t("workspace.deselect")}
          </Button>
          {selectionExtra}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2" data-zone="menus">
          <Button icon={Wrench} data-testid="tools-button" aria-haspopup="menu" disabled={!tracksReady} title={tracksReady ? undefined : t("common.loading")} onClick={menuAt("tools")}>
            {t("workspace.actions")} <ChevronDown size={14} aria-hidden />
          </Button>
          <Button icon={ShieldCheck} data-testid="controls-button" aria-haspopup="menu" onClick={menuAt("controls")}>
            {t("workspace.controls")} <ChevronDown size={14} aria-hidden />
          </Button>
        </div>
        <div className="ml-auto flex shrink-0 flex-wrap items-center gap-2" data-zone="flow">
          <Button variant={stage === "pipeline" ? "primary" : "secondary"} icon={Play} data-testid="run-pipeline" onClick={onRunPipeline} title={pipelineTip}>
            {t("common.runPipeline2")}
            {pending.length > 0 && (
              <Badge tone="warn" data-testid="pipeline-pending">
                {t("workspace.pendingBadge", { n: pending.length })}
              </Badge>
            )}
          </Button>
          <Link
            to="/export"
            search={blocked.length > 0 && stage === "export" ? { exclude: blocked.map((a) => a.id).join(",") } : {}}
            className={`btn ${stage === "export" ? "btn-primary" : ""}`}
            data-testid="go-export"
            title={t("workspace.nextStepWrite")}
          >
            {exportLabel} <ArrowRight size={16} aria-hidden />
          </Link>
        </div>
      </div>

      {menu?.kind === "tools" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="min-w-64 py-1" label={t("workspace.actions")}>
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
          <MenuHeading>{t("common.album")}</MenuHeading>
          <MenuItem
            disabled={nSelected === 0}
            onClick={() => {
              setMenu(null);
              setMoveIds(selectedTrackIds());
            }}
          >
            {t("workspace.moveTracks")}
          </MenuItem>
          <MenuItem
            data-testid="merge-albums"
            onClick={() => {
              setMenu(null);
              setMergeIds(selectedAlbumIds());
            }}
          >
            {t("workspace.mergeAlbums2")}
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

      {menu?.kind === "controls" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="min-w-72 py-1" label={t("workspace.controls")}>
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

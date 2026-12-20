import { workspaceFilter } from "../pages/workspacePosition";
import { Link } from "@tanstack/react-router";
import { ArrowRight, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import type { AlbumSummary, TrackRow } from "../api/types";
import { albumTitle, formatDuration } from "../lib";
import { useT } from "../i18n";
import { AlbumInfo } from "./AlbumStatus";
import { Cover } from "./Cover";
import { SourceBadge } from "./SourceBadge";
import { FlowSteps } from "./FlowSteps";
import { UndoRedo } from "./UndoRedo";
import { AlbumGuide, guideState } from "./AlbumGuide";

export function AlbumHeader({
  album,
  tracks,
  selectionActive,
  hiddenTracks,
  onRules,
  exportAction,
  onSpectrogram,
  onFocusTag,
}: {
  album: AlbumSummary;
  tracks: TrackRow[];
  selectionActive: boolean;
  hiddenTracks: number;
  onRules: () => void;
  exportAction?: ReactNode;
  onSpectrogram: () => void;
  onFocusTag: (tag: string) => void;
}) {
  const t = useT();
  const state = guideState(album);
  const first = tracks[0];
  const cover = first?.pictures[0];
  const coverInfo = cover ? t("workspace.embeddedCoverInfo", { width: cover.width, height: cover.height, mime: cover.mime ?? "", size: Math.round(cover.size / 1024) }) : undefined;
  const meta = [
    album.artist ?? t("workspace.unknownArtist"),
    album.year ? String(album.year) : null,
    t("count.track", { n: album.track_count }),
    album.disc_count > 1 ? t("workspace.discsN", { n: album.disc_count }) : null,
    formatDuration(album.duration),
    album.unexported_changes > 0 ? t("workspace.toExportN", { n: album.unexported_changes }) : null,
  ].filter(Boolean);
  return (
    <div className="space-y-3" data-testid="album-header">
      <div className="flex flex-wrap items-center gap-3">
        <nav aria-label={t("common.path")} className="flex min-w-0 flex-wrap items-center gap-1 text-xs text-zinc-500 dark:text-zinc-400">
          <Link to="/" search={{ missing: workspaceFilter(album.id) }} className="link">
            {t("common.workspace")}
          </Link>
          <ChevronRight size={12} aria-hidden />
          <span aria-current="page" className="truncate text-zinc-700 dark:text-zinc-300">
            {albumTitle(album)}
          </span>
        </nav>
        <div className="ml-auto flex items-center gap-2">
          <UndoRedo />
        </div>
      </div>
      <FlowSteps />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <Cover albumId={album.id} has={album.cover !== null} size={256} px={64} />
        <div className="min-w-0 flex-1 basis-72">
          <h1 className="truncate text-xl font-semibold" title={albumTitle(album)}>
            {albumTitle(album)}
          </h1>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm text-zinc-500 dark:text-zinc-400" data-testid="album-meta">
            <span>{meta.join(" · ")}</span>
            <SourceBadge kind={album.source_kind} summary={album.source_summary} />
            <AlbumInfo album={album} coverInfo={coverInfo} onSpectrogram={onSpectrogram} onFocusTag={onFocusTag} />
          </p>
        </div>
        {!album.version_status && (exportAction ?? <Link to="/export" search={{ only: String(album.id) }}
          className={`btn ${state.ready ? "btn-primary" : ""}`}
          data-testid="go-export" title={t("workspace.exportThisAlbum")}>
          {t("workspace.goToExport")} <ArrowRight size={16} aria-hidden />
        </Link>)}
      </div>
      {tracks.length > 0 && <AlbumGuide album={album} state={state} selectionActive={selectionActive}
        hiddenTracks={hiddenTracks} onFocusTag={onFocusTag} onRules={onRules} />}
    </div>
  );
}

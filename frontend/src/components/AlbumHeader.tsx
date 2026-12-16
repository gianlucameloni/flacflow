import { Link } from "@tanstack/react-router";
import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import type { AlbumSummary, TrackRow } from "../api/types";
import { albumTitle, formatDuration } from "../lib";
import { useT } from "../i18n";
import { AlbumInfo } from "./AlbumStatus";
import { Cover } from "./Cover";
import { SourceBadge } from "./SourceBadge";
import { FlowSteps } from "./FlowSteps";
import { ProviderPicker, ruleProviderOf } from "./ProviderPicker";
import { SettingsLink } from "./SettingsLink";
import { UndoRedo } from "./UndoRedo";
import { WorkflowButtons } from "./WorkflowButtons";

/**
 * The compact header of the album page (DESIGN 18.12): breadcrumb with Undo/Redo, the flow steps, then one block with
 * the 64 px cover, the title, one meta line with «Album info», and on the right the rules (provider, «Apply rules…»)
 * and «Export →». What used to be a status card is the «To review» strip under it.
 */
export function AlbumHeader({
  album,
  tracks,
  onRun,
  runTitle,
  exportAction,
  onSpectrogram,
  onQualityReport,
  onFocusTag,
}: {
  album: AlbumSummary;
  tracks: TrackRow[];
  onRun: () => void;
  runTitle: string;
  exportAction?: ReactNode;
  onSpectrogram: () => void;
  onQualityReport: () => void;
  onFocusTag: (tag: string) => void;
}) {
  const t = useT();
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
          <Link to="/" className="link">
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
            {tracks.length > 0 && <button className="link" type="button" aria-haspopup="dialog" onClick={onQualityReport}>{t("qualityReport.title")}</button>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link className="btn btn-primary" data-testid="normalize-album" to="/album/$albumId" params={{ albumId: String(album.id) }} search={{review:"normalize"}}>{t("norm.title")}</Link>
          <span className="text-sm text-zinc-500 dark:text-zinc-400">{t("workspace.rulesLabel")}</span>
          <ProviderPicker album={album} hideEdit />
          {ruleProviderOf(album) !== null && (
            <SettingsLink button search={{ tab: "albums", section: "rules", provider: String(ruleProviderOf(album)) }} data-testid="provider-rules-link">
              {t("settingsSec.editRules")}
            </SettingsLink>
          )}
          <WorkflowButtons onRun={onRun} title={runTitle} albumId={album.id} exportAction={exportAction} />
        </div>
      </div>
    </div>
  );
}

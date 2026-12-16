import { Link } from "@tanstack/react-router";
import { ArrowRight, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import type { AlbumSummary, TrackRow } from "../api/types";
import { albumTitle, formatDuration } from "../lib";
import { useT } from "../i18n";
import { AlbumStatus, AlbumInfo } from "./AlbumStatus";
import { Cover } from "./Cover";
import { SourceBadge } from "./SourceBadge";
import { FlowSteps } from "./FlowSteps";
import { UndoRedo } from "./UndoRedo";
import { albumStatus } from "./statusModel";
import { Button } from "./ui/Button";
import { Badge } from "./ui/Badge";

export function AlbumHeader({
  album,
  tracks,
  onRun,
  selectionActive,
  exportAction,
  onSpectrogram,
  onFocusTag,
}: {
  album: AlbumSummary;
  tracks: TrackRow[];
  onRun: () => void;
  selectionActive: boolean;
  exportAction?: ReactNode;
  onSpectrogram: () => void;
  onFocusTag: (tag: string) => void;
}) {
  const t = useT();
  const draft = album.normalization_status;
  const model = albumStatus(album);
  const provider = album.provider_name ?? album.suggested_provider_name;
  const filled = album.rules_fill ?? [];
  const missing = [...new Set(album.findings.filter(f => !f.dismissed && f.key.startsWith("tag_missing:"))
    .map(f => f.key.split(":")[1]!).filter(tag => !filled.includes(tag)))];
  const pendingOnly = model.level === "pending" && !model.decision.length && !model.suggestions.length;
  const needsGuide = !!draft || !!missing.length || !!model.decision.length;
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
          </p>
        </div>
        <div id="album-advanced-slot" />
        {!album.version_status && (exportAction ?? <Link to="/export" search={{ only: String(album.id) }}
          className={`btn ${!needsGuide && model.level === "ready" ? "btn-primary" : ""}`}
          data-testid="go-export" title={t("workspace.exportThisAlbum")}>
          {t("workspace.goToExport")} <ArrowRight size={16} aria-hidden />
        </Link>)}
      </div>
      {tracks.length > 0 && <section className="rounded-xl border border-zinc-500/30" data-testid="flow-buttons">
        <div className="flex flex-wrap items-center gap-3 p-3">
          <div className="min-w-0 flex-1 basis-96 space-y-2">
            <h2 className="text-sm font-semibold">{t("guide.heading")}</h2>
            {pendingOnly ? (!missing.length && <p className="text-sm">{t("guide.optional")}</p>) :
              <AlbumStatus album={album} density="strip" onFocusTag={onFocusTag} selectionActive={selectionActive} />}
            {album.pipeline_pending && !!missing.length && <p className="text-sm">{t("guide.missing", { tags: missing.join(", ") })}</p>}
          </div>
          <Link className={`btn ${needsGuide ? "btn-primary" : ""}`} data-testid="normalize-album" to="/album/$albumId"
            params={{ albumId: String(album.id) }} search={{review:"normalize"}}>
            {draft ? t(draft.stale ? "guide.compare" : draft.step < 0 ? "guide.resumeStart" : "guide.resume", { n: draft.step + 1 }) : t("norm.title")}
          </Link>
        </div>
        <div className="flex flex-wrap items-center gap-2 border-t border-zinc-500/20 px-3 py-2 text-sm">
          <span className="font-medium">{t("workspace.rulesLabel")} · {[provider, album.rules_use_common && t("be.label.pipeline_common")].filter(Boolean).join(" + ")}</span>
          {provider && !album.provider_name && <Badge>{t("guide.suggested")}</Badge>}
          {album.pipeline_pending && <Badge tone="warn" data-testid="pipeline-pending">{t("workspace.pendingThisAlbum")}</Badge>}
          <div className="min-w-0 flex-1 basis-64 text-xs text-zinc-600 dark:text-zinc-400">
            {t(draft ? "guide.savedOnly" : "guide.scope")}
            {!!filled.length && <p>{t("guide.filled", { tags: filled.join(", ") })}</p>}
          </div>
          {!!album.rule_conflicts && <Badge tone="warn">{t("guide.overlap", { tags: album.rule_conflict_fields?.join(", ") ?? "" })}</Badge>}
          <Button className="ml-auto" title={t("workspace.runTheRules")} size="sm" variant={album.pipeline_pending ? (needsGuide ? "secondary" : "primary") : "ghost"} data-testid="run-pipeline"
            disabled={album.version_status === "excluded"} onClick={onRun} aria-haspopup="dialog">
            {t("common.runRules2")}
          </Button>
        </div>
      </section>}
    </div>
  );
}

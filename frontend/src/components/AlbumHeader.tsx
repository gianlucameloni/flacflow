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
import { Badge } from "./ui/Badge";

export function AlbumHeader({
  album,
  tracks,
  selectionActive,
  exportAction,
  onSpectrogram,
  onFocusTag,
}: {
  album: AlbumSummary;
  tracks: TrackRow[];
  selectionActive: boolean;
  exportAction?: ReactNode;
  onSpectrogram: () => void;
  onFocusTag: (tag: string) => void;
}) {
  const t = useT();
  const draft = album.normalization_status;
  const model = albumStatus(album);
  const provider = album.provider_name ?? album.suggested_provider_name;
  const rulesIncluded = album.pipeline_pending && (!draft || draft.include_rules);
  const filled = rulesIncluded ? album.rules_fill ?? [] : [];
  const missing = [...new Set(album.findings.filter(f => !f.dismissed && f.key.startsWith("tag_missing:"))
    .map(f => f.key.split(":")[1]!).filter(tag => !filled.includes(tag)))];
  const pendingOnly = model.level === "pending" && !model.decision.length && !model.suggestions.length;
  const needsGuide = !!draft || !!missing.length || !!model.decision.length || album.pipeline_pending;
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
      {tracks.length > 0 && <section className="space-y-3 rounded-xl border border-zinc-500/30 p-3" data-testid="flow-buttons">
        <div className="flex flex-wrap items-center gap-3" data-testid="guided-summary">
          <div className="min-w-0 flex-1 basis-96 space-y-1">
            <h2 className="flex flex-wrap items-center gap-2 text-sm font-semibold">
              {t("guide.heading")}
              {album.pipeline_pending && <Badge>{t(draft && !draft.include_rules ? "norm.rulesOut" : "guide.preparation")}</Badge>}
            </h2>
            {!!missing.length && <p className="text-sm">{t("guide.missing", { tags: missing.join(", ") })}</p>}
            {rulesIncluded && <p className="text-xs text-zinc-600 dark:text-zinc-400">
              {[provider, album.rules_use_common && t("be.label.pipeline_common")].filter(Boolean).join(" + ")}
              {provider && !album.provider_name && ` (${t("guide.suggested")})`}
              {" · "}{filled.length ? t("guide.filled", { tags: filled.join(", ") }) : t("guide.scope")}
            </p>}
            {!!album.rule_conflicts && <Badge tone="warn">{t("guide.overlap", { tags: album.rule_conflict_fields?.join(", ") ?? "" })}</Badge>}
          </div>
          <Link className={`btn ${needsGuide ? "btn-primary" : ""}`} data-testid="normalize-album" to="/album/$albumId"
            params={{ albumId: String(album.id) }} search={{review:"normalize"}}>
            {draft ? t(draft.stale ? "guide.compare" : draft.step < 0 ? "guide.resumeStart" : "guide.resume", { n: draft.step + 1 }) : t("norm.title")}
          </Link>
        </div>
        {!pendingOnly && <AlbumStatus album={album} density="strip" onFocusTag={onFocusTag} selectionActive={selectionActive} />}
      </section>}
    </div>
  );
}

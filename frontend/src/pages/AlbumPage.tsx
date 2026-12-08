import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { AlbumBadges, SourceBadges } from "../components/AlbumBadges";
import { WarningChips } from "../components/WarningChips";
import { AnalysisBadge } from "../components/AnalysisBadge";
import { IntegrityBadge } from "../components/IntegrityBadge";
import { Cover } from "../components/Cover";
import { PipelineDialog } from "../components/PipelineDialog";
import { ProviderPicker } from "../components/ProviderPicker";
import { UndoRedo } from "../components/UndoRedo";
import { TrackWorkbench } from "../components/TrackWorkbench";
import { Alert } from "../components/ui/Alert";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { Spinner } from "../components/ui/Spinner";
import { albumTitle, formatDuration } from "../lib";
import { useT } from "../i18n";

export function AlbumPage({ albumId }: { albumId: number }) {
  const t = useT();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const wsLoaded = ws.data?.status === "loaded";
  const q = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId), enabled: wsLoaded });
  const [selection, setSelection] = useState<ReadonlySet<number>>(new Set());
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const tracks = q.data?.tracks;
  const [filter, setFilter] = useState("");
  const visible = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    if (!needle) return tracks ?? [];
    return (tracks ?? []).filter(
      (t) => t.rel_path.toLowerCase().includes(needle) || Object.values(t.tags).some((vs) => vs.some((v) => v.toLowerCase().includes(needle))),
    );
  }, [tracks, filter]);

  if (!ws.isLoading && !wsLoaded)
    return (
      <EmptyState title={t("common.noWorkspaceLoaded")} action={<Link to="/" className="btn btn-primary">{t("common.openAFolder")}</Link>}>
        {t("workspace.openAFolder")}
      </EmptyState>
    );
  if (ws.isLoading || q.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  if (q.error) {
    return (
      <div className="space-y-3">
        <Alert tone="error">{q.error.message}</Alert>
        <Link to="/" className="btn">
          {t("common.workspace")}
        </Link>
      </div>
    );
  }
  const album = q.data!.album;
  const first = tracks?.[0];

  return (
    <div className="space-y-4">
      <PageHeader
        actions={<UndoRedo />}
        title={albumTitle(album)}
        breadcrumb={[
          { label: t("common.workspace"), to: "/" },
          { label: ws.data?.root_rel || ws.data?.name || album.folder_rel.split("/")[0] || t("common.folder"), to: "/" },
          { label: albumTitle(album) },
        ]}
        subtitle={`${album.artist ?? t("workspace.unknownArtist")}${album.year ? ` · ${album.year}` : ""} · ${t("count.track", { n: album.track_count })}${album.disc_count > 1 ? ` · ${t("workspace.discsN", { n: album.disc_count })}` : ""} · ${t.msg(album.format)} · ${formatDuration(album.duration)}`}
      />
      <div className="card flex flex-wrap items-center gap-4 p-4">
        <Cover albumId={album.id} has={album.cover !== null} size={256} px={96} />
        <div className="min-w-0 flex-1 space-y-1.5">
          <p className="font-mono text-xs text-zinc-500 dark:text-zinc-400">{album.folder_rel}</p>
          <div className="flex flex-wrap items-center gap-1.5">
            <IntegrityBadge integrity={album.integrity} />
            <AnalysisBadge analysis={album.analysis} />
            <AlbumBadges album={album} />
          </div>
          <SourceBadges album={album} />
          {album.notes.map((n, i) => (
            <p key={i} className="text-xs text-amber-700 dark:text-amber-300" data-testid="conversion-note-text">
              {t.msg(n)}
            </p>
          ))}
          <WarningChips album={album} />
          {first && first.pictures[0] ? (
            <p className="text-xs text-zinc-500 dark:text-zinc-400">
              {t("workspace.embeddedCoverInfo", {
                width: first.pictures[0].width,
                height: first.pictures[0].height,
                mime: first.pictures[0].mime ?? "",
                size: Math.round(first.pictures[0].size / 1024),
              })}
            </p>
          ) : (
            album.cover === "file" && <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.coverFromThe")}</p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <span className="text-sm text-zinc-500 dark:text-zinc-400">{t("common.provider")}</span>
          <ProviderPicker album={album} />
        </div>
      </div>

      {album.track_count === 0 ? (
        <EmptyState title={t("workspace.thisAlbumIs")}>
          {t("workspace.tracksWereMerged")}{" "}
          <Link to="/" className="link">
            {t("workspace.backToWorkspace")}
          </Link>
        </EmptyState>
      ) : (
        <TrackWorkbench
          tracks={visible}
          allTracks={tracks ?? []}
          mode="album"
          selection={selection}
          onSelectionChange={setSelection}
          filters={
            <div className="relative">
              <Search size={14} aria-hidden className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-zinc-500" />
              <input className="input w-56 !pl-7" placeholder={t("workspace.filterTagsFiles")} aria-label={t("workspace.filter")} value={filter} onChange={(e) => setFilter(e.target.value)} />
            </div>
          }
          countLabel={`${visible.length} / ${t("count.track", { n: tracks?.length ?? 0 })}`}
          onRunPipeline={(ids) => setRequest(ids.length > 0 ? { track_ids: ids } : { album_ids: [album.id] })}
          pipelineTitle={(n) => (n > 0 ? t("workspace.runPipelineOnN", { n }) : t("workspace.runThePipeline"))}
          checkRequest={(ids) => (ids.length > 0 ? { track_ids: ids } : { album_ids: [album.id] })}
        />
      )}
      <PipelineDialog request={request} title={t("workspace.runPipelineTitle", { name: albumTitle(album) })} onClose={() => setRequest(null)} />
    </div>
  );
}

import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { AlbumStatus } from "../components/AlbumStatus";
import { SpectrogramDialog } from "../components/SpectrogramDialog";
import { Cover } from "../components/Cover";
import { PipelineDialog } from "../components/PipelineDialog";
import { ProviderPicker } from "../components/ProviderPicker";
import { ReviewPanel, isReviewKind, reviewMargin } from "../components/ReviewPanel";
import { UndoRedo } from "../components/UndoRedo";
import { WorkflowButtons } from "../components/WorkflowButtons";
import { TrackWorkbench } from "../components/TrackWorkbench";
import { Alert } from "../components/ui/Alert";
import { EmptyState } from "../components/ui/EmptyState";
import { FlowSteps } from "../components/FlowSteps";
import { PageHeader } from "../components/ui/PageHeader";
import { Spinner } from "../components/ui/Spinner";
import { albumTitle, formatDuration } from "../lib";
import { useT } from "../i18n";

export function AlbumPage({ albumId, focusTag, review, release }: { albumId: number; focusTag?: string; review?: string; release?: string }) {
  const t = useT();
  const navigate = useNavigate();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const wsLoaded = ws.data?.status === "loaded";
  const q = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId), enabled: wsLoaded });
  const [selection, setSelection] = useState<ReadonlySet<number>>(new Set());
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const tracks = q.data?.tracks;
  // a status item «Vai al campo»: select every track of the album and focus that field of the side panel
  const [focusReq, setFocusReq] = useState<{ tag: string; id: number } | null>(null);
  const [spectroId, setSpectroId] = useState<number | null>(null);
  const askFocus = (tag: string) => {
    setSelection(new Set((tracks ?? []).map((x) => x.id)));
    setFocusReq((r) => ({ tag, id: (r?.id ?? 0) + 1 }));
  };
  const askedFocus = useMemo(() => ({ done: false }), [albumId, focusTag]);
  useEffect(() => {
    if (focusTag && tracks && tracks.length > 0 && !askedFocus.done) {
      askedFocus.done = true;
      askFocus(focusTag);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusTag, tracks]);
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
  // scope of "Applica regole": the selected tracks, else the whole album
  const runRules = (ids: number[]) => setRequest(ids.length > 0 ? { track_ids: ids } : { album_ids: [album.id] });
  const rulesTitle = selection.size > 0 ? t("workspace.runPipelineOnN", { n: selection.size }) : t("workspace.runThePipeline");

  const reviewKind = isReviewKind(review) ? review : null;
  const closeReview = () => void navigate({ to: "/album/$albumId", params: { albumId: String(albumId) }, search: focusTag ? { focus: focusTag } : {}, replace: true });

  return (
    <div className={`space-y-4 ${reviewKind ? reviewMargin(reviewKind) : ""}`}>
      {reviewKind && <ReviewPanel albumId={albumId} kind={reviewKind} onClose={closeReview} release={release} />}
      <PageHeader
        actions={<UndoRedo />}
        title={albumTitle(album)}
        breadcrumb={[{ label: t("common.workspace"), to: "/" }]}
        subtitle={`${album.artist ?? t("workspace.unknownArtist")}${album.year ? ` · ${album.year}` : ""} · ${t("count.track", { n: album.track_count })}${album.disc_count > 1 ? ` · ${t("workspace.discsN", { n: album.disc_count })}` : ""} · ${t.msg(album.format)} · ${formatDuration(album.duration)}${album.unexported_changes > 0 ? ` · ${t("status.unexportedChanges", { n: album.unexported_changes })}` : ""}`}
      />
      <FlowSteps />
      <div className="card flex flex-wrap items-start gap-4 p-4">
        <Cover albumId={album.id} has={album.cover !== null} size={256} px={96} />
        <div className="min-w-0 flex-1">
          <AlbumStatus
            album={album}
            density="card"
            onFocusTag={askFocus}
            coverInfo={
              first && first.pictures[0]
                ? t("workspace.embeddedCoverInfo", {
                    width: first.pictures[0].width,
                    height: first.pictures[0].height,
                    mime: first.pictures[0].mime ?? "",
                    size: Math.round(first.pictures[0].size / 1024),
                  })
                : undefined
            }
            onSpectrogram={() => {
              const sus = (tracks ?? []).find((x) => x.analysis.data && ["upsampled", "lossy_source", "fake_24bit"].includes(x.analysis.data.verdict)) ?? (tracks ?? []).find((x) => x.analysis.data);
              if (sus) setSpectroId(sus.id);
            }}
          />
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="flex items-center gap-2">
            <span className="text-sm text-zinc-500 dark:text-zinc-400">{t("workspace.rulesLabel")}</span>
            <ProviderPicker album={album} />
          </div>
          <WorkflowButtons onRun={() => runRules([...selection])} title={rulesTitle} />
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
              <input data-filter-input className="input w-56 !pl-7" placeholder={t("workspace.filterTagsFiles")} aria-label={t("workspace.filter")} value={filter} onChange={(e) => setFilter(e.target.value)} />
            </div>
          }
          countLabel={`${visible.length} / ${t("count.track", { n: tracks?.length ?? 0 })}`}
          onRunPipeline={runRules}
          checkRequest={(ids) => (ids.length > 0 ? { track_ids: ids } : { album_ids: [album.id] })}
          focusRequest={focusReq}
        />
      )}
      <SpectrogramDialog track={(tracks ?? []).find((x) => x.id === spectroId) ?? null} onClose={() => setSpectroId(null)} />
      <PipelineDialog request={request} title={t("workspace.runPipelineTitle", { name: albumTitle(album) })} onClose={() => setRequest(null)} />
    </div>
  );
}

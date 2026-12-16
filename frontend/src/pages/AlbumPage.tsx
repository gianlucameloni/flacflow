import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "@tanstack/react-router";
import { Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { AlbumStatus } from "../components/AlbumStatus";
import { SpectrogramDialog } from "../components/SpectrogramDialog";
import { Normalization } from "../components/normalize/Normalization";
import { AlbumHeader } from "../components/AlbumHeader";
import { AlbumQualityReport } from "../components/AlbumQualityReport";
import { PipelineDialog } from "../components/PipelineDialog";
import { ReviewPanel, isReviewKind } from "../components/ReviewPanel";
import { DEFAULT_ALBUM_FIELDS } from "../components/SelectionPanel";
import { TrackWorkbench } from "../components/TrackWorkbench";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Spinner } from "../components/ui/Spinner";
import { albumTitle } from "../lib";
import { useT } from "../i18n";
import { exportReturnForAlbum } from "./exportReturn";
import { RestoreVersion, VersionComparison } from "./VersionComparison";

export function AlbumPage({ albumId, focusTag, review, release, field, mode }: { albumId: number; focusTag?: string; review?: string; release?: string; field?: string; mode?: string }) {
  const t = useT();
  const navigate = useNavigate();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const wsLoaded = ws.data?.status === "loaded";
  const locationKey = useLocation({ select: (location) => location.state.__TSR_key });
  const [enteredFromExport] = useState(() => exportReturnForAlbum(ws.data?.id, albumId, locationKey));
  const exportReturn = enteredFromExport?.workspaceId === ws.data?.id && enteredFromExport?.albumId === albumId
    ? enteredFromExport : undefined;
  const returnToExport = exportReturn && (
    <Link
      to="/export"
      search={exportReturn.search}
      state={{ exportResumeKey: exportReturn.albumKey }}
      className="btn"
      data-testid="return-to-export"
    >
      {t("export.backToExport")}
    </Link>
  );
  const q = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId), enabled: wsLoaded });
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const versionStatus = albums.data?.find((item) => item.id === albumId)?.version_status;
  const versions = useQuery({
    queryKey: ["albums", "versions", ws.data?.id],
    queryFn: api.workspaceVersions,
    enabled: wsLoaded && versionStatus === "pending",
  });
  const [comparing, setComparing] = useState(false);
  const [selection, setSelection] = useState<ReadonlySet<number>>(new Set());
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const tracks = q.data?.tracks;
  // a status item «Compila DATE →»: with nothing selected, the album fields of the panel (clearing the selection);
  // a tag that is not an album field selects every track of the album and focuses that field of the panel
  const general = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings, enabled: wsLoaded });
  const albumFields = general.data?.album_fields ?? DEFAULT_ALBUM_FIELDS;
  const [focusReq, setFocusReq] = useState<{ tag: string; id: number } | null>(null);
  const [spectroId, setSpectroId] = useState<number | null>(null);
  const [reportAlbumId, setReportAlbumId] = useState<number | null>(null);
  const askFocus = (tag: string) => {
    setSelection(albumFields.some((k) => k.toUpperCase() === tag.toUpperCase()) ? new Set() : new Set((tracks ?? []).map((x) => x.id)));
    setFocusReq((r) => ({ tag, id: (r?.id ?? 0) + 1 }));
  };
  const askedFocus = useMemo(() => ({ done: false }), [albumId, focusTag]);
  useEffect(() => {
    if (focusTag && tracks && tracks.length > 0 && general.data && !askedFocus.done) {
      askedFocus.done = true;
      askFocus(focusTag);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusTag, tracks, general.data]);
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
        {returnToExport ?? <Link to="/" className="btn">{t("common.workspace")}</Link>}
      </div>
    );
  }
  const album = q.data!.album;
  const versionData = versions.data?.workspace_id === ws.data?.id ? versions.data : undefined;
  const comparison = versionData?.groups.findIndex((group) => group.album_ids.includes(albumId)) ?? -1;
  // scope of "Applica regole": the selected tracks, else the whole album
  const runRules = (ids: number[]) => {
    if (versionStatus === "pending") setComparing(true);
    else if (versionStatus !== "excluded") setRequest(ids.length > 0 ? { track_ids: ids } : { album_ids: [album.id] });
  };
  const rulesTitle = selection.size > 0 ? t("workspace.runRulesOnN", { n: selection.size }) : t("workspace.runTheRules");

  const order = (albums.data??[]).filter(a=>!a.version_status).map(a=>a.id);
  let sequence = order;
  if (review==="normalize") {
    try {
      const previous = JSON.parse(sessionStorage.getItem("ff-normalize-order")??"null");
      if (previous?.workspaceId===ws.data?.id && previous.ids.includes(albumId)) sequence=previous.ids.filter((id:number)=>order.includes(id));
    } catch { /* use workspace order */ }
  }
  const reviewKind = isReviewKind(review) ? review : null;
  const closeReview = () => void navigate({ to: "/album/$albumId", params: { albumId: String(albumId) }, search: focusTag ? { focus: focusTag } : {}, replace: true });

  return (
    <div className="space-y-4">
      {review==="normalize"&&<Normalization key={albumId} data={q.data!} close={closeReview} nextId={sequence.includes(albumId)?sequence[sequence.indexOf(albumId)+1]:undefined} start={field}/>}
      {reviewKind && <ReviewPanel albumId={albumId} kind={reviewKind} onClose={closeReview} release={release} field={field} mode={mode} />}
      <AlbumHeader
        album={album}
        tracks={tracks ?? []}
        exportAction={returnToExport}
        onRun={() => runRules([...selection])}
        runTitle={rulesTitle}
        onFocusTag={askFocus}
        onQualityReport={() => setReportAlbumId(album.id)}
        onSpectrogram={() => {
          const sus = (tracks ?? []).find((x) => x.analysis.data && ["upsampled", "lossy_source", "fake_24bit"].includes(x.analysis.data.verdict)) ?? (tracks ?? []).find((x) => x.analysis.data);
          if (sus) setSpectroId(sus.id);
        }}
      />
      {versionStatus === "pending" && (
        <Alert tone="warn" data-testid="album-versions">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t(versions.error ? "versions.failed" : "versions.reviewHelp")}</span>
            <Button size="sm" disabled={comparison < 0} onClick={() => setComparing(true)}>{t("versions.compare")}</Button>
          </div>
        </Alert>
      )}
      {versionStatus === "excluded" && ws.data?.id != null && (
        <Alert tone="info" data-testid="album-version-excluded">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("versions.excludedHelp")}</span>
            <RestoreVersion workspaceId={ws.data.id} albumId={albumId} />
          </div>
        </Alert>
      )}
      {versionStatus === "pending" && comparing && versionData && comparison >= 0 && (
        <VersionComparison albums={albums.data ?? []} data={versionData} initial={comparison} onClose={() => setComparing(false)} />
      )}
      <AlbumStatus album={album} density="strip" onFocusTag={askFocus} selectionActive={selection.size > 0} />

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
          filter={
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
      <AlbumQualityReport showAccurateRip={ws.data?.source_kind === "cue" && general.data?.accuraterip_enabled === true} album={album} tracks={tracks ?? []} open={reportAlbumId === album.id} onClose={() => setReportAlbumId(null)} />
      <SpectrogramDialog track={(tracks ?? []).find((x) => x.id === spectroId) ?? null} onClose={() => setSpectroId(null)} />
      <PipelineDialog request={request} title={t("workspace.runRulesTitle", { name: albumTitle(album) })} onClose={() => setRequest(null)} />
    </div>
  );
}

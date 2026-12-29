import { useWorkspacePosition } from "./workspacePosition";
import { albumsByArtist } from "../albumOrder";
import { AppendSource } from "../components/AppendSource";
import { RemoveAlbums } from "../components/RemoveAlbums";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearch } from "@tanstack/react-router";
import { Archive, ArrowRight, ChevronDown, Eye, EyeOff, Play, Users, X } from "lucide-react";
import { type ReactNode, Suspense, lazy, memo, useEffect, useMemo, useState } from "react";
import { api, type WorkspacePreferences } from "../api/client";
import type { WorkspaceArtistCredits } from "../api/artistCredits";
import type { AlbumSummary, PipelineRequest, Progress as LoadProgress } from "../api/types";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { toPlayItem, usePlayer } from "../components/Player";
import { Cover } from "../components/Cover";
import { AutoSimulation } from "../components/AutoSimulation";
import { AlbumStatus } from "../components/AlbumStatus";
import { SourceBadge } from "../components/SourceBadge";
import { MenuHeading, MenuItem, Popover, anchorOf, type Anchor } from "../components/Popover";
import { useBulkFillState } from "../hooks/useBulkFill";
import { PipelineDialog } from "../components/PipelineDialog";
import { ProviderPicker, useProviders } from "../components/ProviderPicker";
import { UndoRedo } from "../components/UndoRedo";
import { AlbumRowActions, AlbumWorkflow, albumFlow, rememberAlbumOrder } from "../components/AlbumWorkflow";
import { LibraryNotice, useLibraryHints } from "../components/LibraryNotice";
import { IntlImportReview } from "../components/IntlImportReview";
import { ChangedLegend, WorkspaceActionBar } from "../components/WorkspaceActionBar";
import { useRememberVisit, useVisit } from "../hooks/useVisit";
import { usePersistentState } from "../hooks/usePersistentState";
import { albumTitle, fmtSize, formatDuration } from "../lib";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { FlowSteps } from "../components/FlowSteps";
import { PageHeader } from "../components/ui/PageHeader";
import { Progress } from "../components/ui/Progress";
import { albumStatus, isBlocked, preparationFields } from "../components/statusModel";
import { Spinner } from "../components/ui/Spinner";
import { Segmented, TabPanel } from "../components/ui/Tabs";
import { WorkspaceReview, workspaceReviewItems } from "./WorkspaceReview";
import { FolderBrowser } from "./FolderBrowser";
import { markWorkspaceClosed, useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { labelMap, msgCode, useT } from "../i18n";
import { Loading } from "../components/ui/QueryState";

const AlbumGroupingDialog = lazy(() => import("../components/AlbumGroupingDialog").then(m => ({ default: m.AlbumGroupingDialog })));
const WorkspaceArtistCreditReview = lazy(() => import("../components/WorkspaceArtistCreditReview").then(m => ({ default: m.WorkspaceArtistCreditReview })));
const TagCoverageDialog = lazy(() => import("../components/TagCoverageDialog").then(m => ({ default: m.TagCoverageDialog })));
const BulkFillReview = lazy(() => import("../components/BulkFillReview").then(m => ({ default: m.BulkFillReview })));
const VersionComparison = lazy(() => import("./VersionComparison").then(m => ({ default: m.VersionComparison })));
const AllTracksView = lazy(() => import("./AllTracksView").then((m) => ({ default: m.AllTracksView })));

const STAGE_LABELS = labelMap("loadStage");

function LoadingView({ progress }: { progress?: LoadProgress | null }) {
  const t = useT();
  const pct = progress && progress.total > 0 ? Math.round((progress.done / progress.total) * 100) : null;
  return (
    <div className="card mx-auto max-w-xl space-y-3 p-6">
      <h1 className="text-lg font-semibold">{t("workspace.loadingTheWorkspace")}</h1>
      <p className="text-sm text-zinc-500 dark:text-zinc-400">
        {progress ? (STAGE_LABELS[progress.stage] ?? t.msg(progress.message)) : t("workspace.starting")}
        {progress && progress.stage === "scanning" && progress.done > 0 ? ` — ${t("workspace.filesFoundN", { n: progress.done })}` : ""}
        {progress && (progress.stage === "reading" || progress.stage === "converting") ? ` — ${progress.done} / ${progress.total}` : ""}
        {progress && progress.stage === "splitting" ? ` · ${progress.done} / ${progress.total}` : ""}
        {progress && progress.stage === "extracting" && progress.total > 0 ? ` — ${fmtSize(progress.done)} / ${fmtSize(progress.total)}` : ""}
      </p>
      <Progress done={progress?.done ?? 0} total={pct === null ? 0 : progress?.total} />
    </div>
  );
}

// Selection and playback change frequently. Reuse unchanged cells across those renders.
const AlbumDetails = memo(function AlbumDetails({ a }: { a: AlbumSummary }) {
  const t = useT();
  const { missing } = preparationFields(a);
  const sourceFormats = a.source_kind === "lossless" ? a.source_formats.filter((f) => f !== "FLAC") : [];
  return (
    <>
      <td className="px-3 py-2">
        <SourceBadge stacked kind={a.source_kind} summary={a.source_summary} />
        {sourceFormats.length > 0 && a.source_formats.length > 1 && (
          <div className="text-xs text-zinc-600 dark:text-zinc-400">
            {t("status.fromFormat", { format: sourceFormats.join(", ") })}
          </div>
        )}
      </td>
      <td className="px-3 py-2">
        <ProviderPicker album={a} compact />
      </td>
      <td className="px-3 py-2">
        <AlbumStatus album={a} density="cell" />
        {a.pipeline_pending && missing.length > 0 && (
          <div className="mt-1 text-xs text-zinc-600 [overflow-wrap:anywhere] dark:text-zinc-400">
            {t("workspace.stillMissing", { tags: missing.join(", ") })}
          </div>
        )}
      </td>
    </>
  );
});

function AlbumRow({ related, remember, a, checked, onToggle, compare, onListen, multiArtist, reviewCredits }: {
  related: boolean; remember: () => void; onListen: () => void; compare?: () => void; a: AlbumSummary; checked: boolean; onToggle: () => void;
  multiArtist: boolean; reviewCredits: boolean;
}) {
  const t = useT();
  const subtitle = [
    a.artist ?? t("workspace.unknownArtist"),
    a.year,
    t("count.track", { n: a.track_count }) + (a.disc_count > 1 ? ` · ${t("workspace.discsN", { n: a.disc_count })}` : ""),
    formatDuration(a.duration),
    a.unexported_changes > 0 ? t("status.unexportedChanges", { n: a.unexported_changes }) : null,
  ].filter(Boolean);
  return (
    <tr
      className={`border-t border-zinc-100 dark:border-zinc-800 ${checked ? "bg-(--surface-selected)" : "hover:bg-zinc-50 dark:hover:bg-zinc-800/50"}`}
      data-pending-credits={reviewCredits || undefined}
      data-album-id={a.id}
      data-album-status={albumStatus(a).level}
    >
      <td className="px-3 py-2">
        <input type="checkbox" checked={checked} onChange={onToggle} aria-label={t("tools.selectNamed", { name: albumTitle(a) })} />
      </td>
      <td className="px-3 py-2">
        <button type="button" className="group relative block rounded-chip" data-testid="workspace-play"
          aria-label={t("listen.album", { name: albumTitle(a) })} title={t("listen.album", { name: albumTitle(a) })} onClick={onListen}>
          <Cover albumId={a.id} has={a.cover !== null} />
          <span className="absolute -right-1 -bottom-1 grid size-6 place-items-center rounded-full bg-zinc-900/80 text-white group-hover:bg-indigo-600 group-hover:text-(--on-accent)"><Play size={13} aria-hidden /></span>
        </button>
      </td>
      <td className="min-w-0 px-3 py-2">
        <Link to="/album/$albumId" params={{ albumId: String(a.id) }} className="link font-semibold [overflow-wrap:anywhere]" onClick={remember}>
          {albumTitle(a)}
        </Link>
        {related && <Badge className="ml-2" tone="info">{t("library.related")}</Badge>}
        {compare && <button className="ml-2" onClick={compare} data-testid="version-badge"><Badge tone="info">{t("versions.badge")}</Badge></button>}
        {a.version_status === "excluded" && <Badge className="ml-2">{t("versions.excludedBadge")}</Badge>}
        <div className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="album-subtitle">
          {subtitle.join(" · ")}
        </div>
        {(multiArtist || reviewCredits) && (
          <div className="mt-1 flex flex-wrap items-center gap-2">
            {multiArtist && <Badge data-testid="workspace-multi-artist">{t("artistCredits.multiple")}</Badge>}
            {reviewCredits && (
              <Link to="/album/$albumId" params={{ albumId: String(a.id) }} search={{ review: "normalize", field: "artists" }}
                className="hover:underline" onClick={remember} title={t("artistCredits.normalize")}>
                <Badge tone="warn"><Users size={13} aria-hidden /> {t("artistCredits.suggestion")}</Badge>
              </Link>
            )}
          </div>
        )}
      </td>
      <AlbumDetails a={a} />
      <AlbumRowActions album={a} remember={remember} />
    </tr>
  );
}

function AlbumList({ relatedIds, asideToggle, hiddenAlbums, workspaceId, flowSlot, missing, onClearMissing, compare, artistCredits }: {
  relatedIds: Set<number>; asideToggle: ReactNode;
  hiddenAlbums: ReadonlySet<number>;
  workspaceId: number | undefined; compare: Map<number, () => void>; flowSlot: HTMLElement | null;
  missing?: string; onClearMissing: () => void;
  artistCredits?: WorkspaceArtistCredits;
}) {
  const t = useT();
  const qc = useQueryClient();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const providers = useProviders();
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const coverage = useQuery({ queryKey: ["tag-coverage"], queryFn: api.tagCoverage, enabled: wsLoaded && !!missing });
  useWorkspacePosition(workspaceId, missing, !!albums.data && (!missing || !!coverage.data));
  const player = usePlayer();
  const listen = useMutation({
    mutationFn: (id: number) => api.albumTracks(id),
    onSuccess: ({ tracks, album }) => {
      const queue = tracks.map((track) => toPlayItem(track, albumTitle(album)));
      if (queue[0]) player.play(queue[0], queue, 0);
    },
  });
  const manual = useMutation({ mutationFn: api.compareSelectedVersions });
  const visit = useVisit<number[]>("workspace.albums." + workspaceId);
  const [selection, setPicked] = useState(() => new Set(visit.initial));
  useRememberVisit(visit, () => [...selection]);
  const [onlyRelated, setOnlyRelated] = useState(false);
  const [grouping, setGrouping] = useState(false);
  const [assignMenu, setAssignMenu] = useState<Anchor | null>(null);
  const assign = useMutation({
    mutationFn: api.assignProvider,
    onSuccess: () => void qc.invalidateQueries(),
  });
  if (albums.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("workspace.loadingAlbums")}
      </p>
    );
  if (albums.error) return <Alert tone="error">{albums.error.message}</Alert>;
  const all = albums.data ?? [];
  if (all.length === 0) return <EmptyState title={t("workspace.noFlacFiles")} />;
  // ?missing=TAG: only the albums that miss it or have it on some tracks only (DESIGN 18.17)
  const row = missing ? coverage.data?.tags.find((r) => r.tag === missing) : undefined;
  const missingIds = row ? new Set([...row.album_ids_missing, ...row.album_ids_partial]) : null;
  if (missing && coverage.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("workspace.loadingAlbums")}
      </p>
    );
  const relatedFilter = onlyRelated && relatedIds.size > 0;
  const list = all.filter(a => (!relatedFilter || relatedIds.has(a.id)) && !hiddenAlbums.has(a.id) && (!missingIds || missingIds.has(a.id)));
  const todo = relatedFilter || row || hiddenAlbums.size ? new Set(list.map(a => a.id)) : null;
  const multiple = new Set(artistCredits?.multiple_album_ids);
  const toReview = new Set(artistCredits?.pending.flatMap((credit) => credit.tracks.map((track) => track.album_id)));
  // Explicit selections may span the filter. With no selection, act on the displayed albums.
  const selected = all.filter(a => selection.has(a.id));
  const picked = new Set(selected.map(a => a.id));
  const targets = picked.size ? selected : list;
  const scoped = !!todo || picked.size > 0;
  const scope = scoped ? { album_ids: targets.map(a => a.id) } : { all: true };
  const flow = albumFlow(targets, workspaceId, scoped);
  const tracks = all.flatMap(album => (album.track_ids ?? []).map(id => ({ id, album_id: album.id })));
  const visible = todo ? tracks.filter(track => todo.has(track.album_id)) : tracks;
  const blocked = targets.filter(isBlocked);
  const stage = targets.some(a => a.pipeline_pending) ? "pipeline" : "export";
  const allPicked = list.length > 0 && list.every(a => picked.has(a.id));
  const ruleAlbums = flow.eligible;
  const ruleIds = new Set(ruleAlbums.map(album => album.id));
  const albumToReview = targets.find(a => compare.has(a.id));
  const compareFirst = !!albumToReview && (picked.size > 0 || ruleAlbums.length === 0);
  const runRules = () => {
    if (compareFirst) compare.get(albumToReview.id)?.();
    else if (ruleAlbums.length > 0) setRequest({ album_ids: ruleAlbums.map((a) => a.id) });
  };
  return (
    <div className="space-y-3">
      {manual.error && <Alert tone="error">{manual.error.message}</Alert>}
      {manual.data && <Suspense fallback={null}>
        <VersionComparison albums={all} data={manual.data} initial={0}
          onApplied={() => setPicked(new Set())} onClose={() => manual.reset()} />
      </Suspense>}
      {!targets.length && asideToggle}
      {targets.length > 0 && <WorkspaceActionBar
        hiddenTrackIds={todo ? new Set(tracks.filter(track => !todo.has(track.album_id)).map(track => track.id)) : undefined}
        onVisibleOnly={() => setPicked(new Set(list.filter(album => picked.has(album.id)).map(album => album.id)))}
        rulesTrackIds={tracks.filter(track => ruleIds.has(track.album_id)).map(track => track.id)}
        idle={
          <>
            <span className="text-sm text-zinc-500 dark:text-zinc-400" data-testid="album-count">
              {t("count.album", { n: list.length })}
            </span>
            {asideToggle}
            <ChangedLegend n={list.filter(album => album.tags_changed).length} />
          </>
        }
        selectionLabel={t("workspace.albumsSelectedN", { n: picked.size })}
        nSelected={picked.size}
        onClear={() => setPicked(new Set())}
        selectionExtra={
          <>
            {asideToggle}
            {workspaceId != null && selected.length >= 2 && selected.every(a => a.version_status !== "excluded") && (
              <Button size="sm" data-testid="compare-selected" disabled={manual.isPending} aria-busy={manual.isPending}
                onClick={() => manual.mutate({ workspace_id: workspaceId, album_ids: [...picked] })}>
                {manual.isPending && <Spinner />} {t("versions.compareSelected")}
              </Button>
            )}
            <Button size="sm" disabled={assign.isPending} aria-haspopup="menu" data-testid="assign-provider" onClick={(e) => setAssignMenu(anchorOf(e.currentTarget))}>
              {t("workspace.assignProvider")} <ChevronDown size={14} aria-hidden />
            </Button>
            {workspaceId !== undefined && (
              <Link to="/export" search={{ selection: `${workspaceId}:${[...picked].join(",")}` }} className="btn btn-sm" data-testid="export-selected">
                {t("workspace.exportSelected", { n: picked.size })} <ArrowRight size={14} aria-hidden />
              </Link>
            )}
            {workspaceId != null && <RemoveAlbums workspaceId={workspaceId} selected={selected}
              tracks={tracks} onDone={() => setPicked(new Set())} />}
          </>
        }
        allTracks={picked.size ? tracks : visible}
        tagKeys={(picked.size ? all : list).flatMap(album => album.tag_keys ?? [])}
        selectedTrackIds={() => tracks.filter((x) => picked.has(x.album_id)).map((x) => x.id)}
        visibleTrackIds={() => visible.map((x) => x.id)}
        selectedAlbumIds={() => [...picked]}
        onMergeDone={() => setPicked(new Set())}
        onGroupAlbums={() => setGrouping(true)}
        actionsHeading={picked.size > 0 ? t("workspace.onAlbumsSelectedN", { n: picked.size }) : t(todo ? "workspace.visibleAlbums" : "workspace.onAllTracks")}
        controlsHeading={picked.size > 0 ? t("workspace.onAlbumsSelectedN", { n: picked.size }) : t(todo ? "workspace.visibleAlbums" : "workspace.onAllAlbums")}
        checkRequest={() => scope}
        lyrics={{ albumIds: scope.album_ids ?? [] }}
        onRunPipeline={runRules}
        rulesLabel={compareFirst ? t("versions.compare") : t("workspace.applyRulesToN", { n: ruleAlbums.length })}
      />}
      {targets.length > 0 && <AlbumWorkflow slot={flowSlot} flow={flow} workspaceId={workspaceId} selected={picked.size}
        filtered={!!todo} compareFirst={compareFirst} runRules={runRules} rulesDisabled={!ruleAlbums.length && !albumToReview} />}
      {relatedIds.size > 0 && <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={onlyRelated} onChange={(e) => setOnlyRelated(e.target.checked)} />
        {t("library.filterRelated", { n: relatedIds.size })}
      </label>}
      {missing && row && (
        <Alert tone="info" data-testid="missing-banner" data-tag={missing}>
          <span className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("coverage.banner", { n: list.length, tag: missing })}</span>
            <Button size="sm" variant="ghost" onClick={onClearMissing} data-testid="missing-clear">
              {t("coverage.clear")}
            </Button>
          </span>
        </Alert>
      )}
      {blocked.length > 0 && stage === "export" && (
        <Alert tone="warn" data-testid="blocked-alert">
          {t("workspace.blockedAlbumsN", { n: blocked.length, names: blocked.map(albumTitle).join(", ") })}
        </Alert>
      )}
      {assignMenu && (
        <Popover anchor={assignMenu} onClose={() => setAssignMenu(null)} className="min-w-52 py-1" label={t("workspace.assignProvider")}>
          <MenuHeading>{t("workspace.onAlbumsSelectedN", { n: picked.size })}</MenuHeading>
          {(providers.data?.providers ?? []).map((p) => (
            <MenuItem key={p.id} onClick={() => (setAssignMenu(null), assign.mutate({ album_ids: [...picked], provider_id: p.id }))}>
              {p.name}
            </MenuItem>
          ))}
          <MenuItem onClick={() => (setAssignMenu(null), assign.mutate({ album_ids: [...picked], provider_id: null }))}>{t("common.none")}</MenuItem>
        </Popover>
      )}
      <div className="card relative max-w-full overflow-x-auto">
        <table className="w-full min-w-[69rem] table-fixed text-left text-sm">
          <colgroup>
            <col className="w-10" />
            <col className="w-16" />
            <col />
            <col className="w-40" />
            <col className="w-44" />
            <col className="w-44" />
            <col className="w-36" />
            <col className="w-20" />
          </colgroup>
          <thead>
            <tr>
              <th className="px-3 py-2">
                <input type="checkbox" checked={allPicked} onChange={() => setPicked(allPicked ? new Set() : new Set(list.map((a) => a.id)))} aria-label={t("workspace.selectAllAlbums")} data-testid="select-all-albums" />
              </th>
              <th className="px-3 py-2">
                <span className="sr-only">{t("common.cover")}</span>
              </th>
              <th className="px-3 py-2">{t("common.album")}</th>
              <th className="px-3 py-2">{t("source.column")}</th>
              <th className="px-3 py-2">{t("workspace.rulesLabel")}</th>
              <th className="px-3 py-2">{t("status.column")}</th>
              <th className="px-2 py-2 text-center">{t("workspace.nextStep")}</th>
              <th className="px-2 py-2 text-center">{t("workspace.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {albumsByArtist(list).map((a) => (
              <AlbumRow related={relatedIds.has(a.id)}
                remember={() => rememberAlbumOrder(workspaceId, picked.size && !picked.has(a.id) ? [a] : targets)}
                key={a.id}
                a={a}
                checked={picked.has(a.id)}
                compare={compare.get(a.id)}
                multiArtist={multiple.has(a.id)}
                reviewCredits={toReview.has(a.id)}
                onListen={() => {
                  player.prepareAudio();
                  if (!listen.isPending) listen.mutate(a.id);
                }}
                onToggle={() => {
                  const next = new Set(picked);
                  if (next.has(a.id)) next.delete(a.id);
                  else next.add(a.id);
                  setPicked(next);
                }}
              />
            ))}
          </tbody>
        </table>
      </div>
      <PipelineDialog request={request} title={scoped ? t("workspace.onlyRules", { n: request?.album_ids?.length ?? ruleAlbums.length }) : t("workspace.runRulesOnAllAlbums")} onClose={() => setRequest(null)} />
      {grouping && (
        <Suspense fallback={null}><AlbumGroupingDialog
          onClose={() => setGrouping(false)}
          onApplied={() => { setPicked(new Set()); setGrouping(false); }}
        /></Suspense>
      )}
    </div>
  );
}

type View = "albums" | "tracks" | "review";

declare module "@tanstack/react-router" {
  interface HistoryState {
    workspaceView?: { id: number; view: View };
  }
}

export function WorkspacePage() {
  const t = useT();
  const qc = useQueryClient();
  const ws = useQuery({
    queryKey: ["workspace"],
    queryFn: api.workspace,
    // fallback to polling while loading, in case SSE is blocked by a proxy
    refetchInterval: (q) => (q.state.data?.status === "loading" ? 1500 : false),
  });
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: ws.data?.status === "loaded" });
  const saved = useQuery({ queryKey: ["suspended"], queryFn: api.suspended, enabled: ws.data?.status === "empty" });
  const [name, setName] = useState<string | null>(null);
  const [outputs, saveOutputs] = usePersistentState<Record<number, Omit<WorkspacePreferences, "view">>>("flacflow.workspaceOutputs", {});
  const [releaseId, setReleaseId] = useState<number | null>(null);
  const suspend = useMutation({
    mutationFn: (count: number) => api.suspend(ws.data!.id!, name ?? "", count, { view, ...outputs[ws.data!.id!] }),
    onSuccess: () => { setName(null); markWorkspaceClosed(qc); void qc.invalidateQueries(); },
  });
  const [discardId, setDiscardId] = useState<number | null>(null);
  const discard = useMutation({ mutationFn: api.discardSaved, onSuccess: () => { setDiscardId(null); void qc.invalidateQueries(); } });
  const [restoreId, setRestoreId] = useState<number | null>(null);
  const release = useMutation({ mutationFn: api.releaseSaved, onSuccess: () => void qc.invalidateQueries({ queryKey: ["suspended"] }) });
  const resume = useMutation({ mutationFn: api.resume, onSuccess: (_, item) => {
    if (item.preferences) {
      const { view: tab, profileId, destinations } = item.preferences;
      saveViews({ ...views, [item.id]: tab });
      if (profileId && destinations) saveOutputs({ ...outputs, [item.id]: { profileId, destinations } });
    }
    void qc.invalidateQueries();
  } });
  const [confirmClose, setConfirmClose] = useState(false);
  const refresh = () => {
    void qc.invalidateQueries();
  };
  const versions = useQuery({
    queryKey: ["albums", "versions", ws.data?.id],
    queryFn: api.workspaceVersions,
    enabled: ws.data?.status === "loaded" && (albums.data?.length ?? 0) > 1,
  });
  const [comparison, setComparison] = useState<number | null>(null);
  const pending = ws.data?.unexported_changes?.tracks ?? 0;
  const close = useMutation({
    // with unexported changes the user has just confirmed "Scarta le modifiche" (DESIGN 14.1)
    mutationFn: () => api.closeWorkspace(pending > 0, ws.data?.id),
    onSuccess: () => {
      setConfirmClose(false);
      markWorkspaceClosed(qc);
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      refresh();
    },
  });
  const navigate = useNavigate();
  const search = useSearch({ strict: false }) as { missing?: string; coverage?: "1"; bulkfill?: "1"; view?: "review" };
  const setSearch = (next: { missing?: string; coverage?: "1"; bulkfill?: "1" }) => void navigate({ to: "/", search: next, replace: true });
  // Returning from an album restores this workspace’s tab. A new workspace starts with albums.
  const entry = useLocation({ select: loc => loc.state.workspaceView });
  const [views, saveViews] = usePersistentState<Record<number, View>>("flacflow.workspaceViews", {});
  const workspaceId = ws.data?.id;
  const bulkJob = useBulkFillState();
  const credits = useQuery({
    queryKey: ["albums", "artist-credits", workspaceId],
    queryFn: api.workspaceArtistCredits,
    enabled: ws.data?.status === "loaded",
  });
  const [creditReview, setCreditReview] = useState<number | null>(null);
  const [shownFor, setShownFor] = useState<number | null>(null);
  const showingAside = workspaceId != null && shownFor === workspaceId;
  const excluded = useMemo(() => new Set((albums.data ?? []).filter(a => a.version_status === "excluded").map(a => a.id)), [albums.data]);
  const hiddenAlbums = useMemo(() => showingAside ? new Set<number>() : excluded, [showingAside, excluded]);
  const visit = useVisit<View>("workspace." + workspaceId);
  const view = search.view ?? visit.initial ?? (entry && entry.id === workspaceId ? entry.view : undefined)
    ?? (workspaceId ? views[workspaceId] : undefined) ?? "albums";
  useRememberVisit(visit, () => view);
  const setView = (value: View) => {
    if (workspaceId == null || value === view) return;
    void navigate({ to: "/", search: { missing: search.missing }, state: { workspaceView: { id: workspaceId, view: value } } });
  };
  useEffect(() => {
    if (workspaceId != null && views[workspaceId] !== view) saveViews({ ...views, [workspaceId]: view });
  }, [workspaceId, view, views, saveViews]);
  // the flow buttons ("Applica regole…", "Vai all'export") sit next to the view switcher; the views render into this slot
  const [flowSlot, setFlowSlot] = useState<HTMLElement | null>(null);

  const hints = useLibraryHints(workspaceId, albums.data ?? []);
  if (ws.isLoading)
    return <Loading />;
  if (ws.error) return <Alert tone="error">{t("workspace.backendUnreachable", { message: ws.error.message })}</Alert>;
  const w = ws.data;
  if (search.coverage && (!w || w.status === "empty")) return (
    <EmptyState title={t("tools.tagCoverage")} action={
      <Link to="/" search={{}} className="btn btn-primary">{t("compare.openAWorkspace")}</Link>
    }>
      {t("tools.coverageNeedsWorkspace")}
    </EmptyState>
  );
  if (!w || w.status === "empty") return (
    <div className="space-y-4">
      {release.error && <Alert tone="error">{release.error.message}</Alert>}
      {discard.error && <Alert tone="error">{discard.error.message}</Alert>}
      {(saved.error || resume.error) && <Alert tone="error">{(saved.error ?? resume.error)?.message}</Alert>}
      {!!saved.data?.length && <section className="card space-y-3 p-4">
        <h2 className="font-semibold">{t("sessions.title")}</h2>
        {saved.data.map((item) => (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-3" key={item.id}>
            <div className="min-w-0 break-words">
              <strong>{item.name}</strong>
              <p className="text-sm">{item.roots.join(" · ")}</p>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("count.album", { n: item.albums })} · {t("sessions.pending", { n: item.pending })} · {new Date(item.saved).toLocaleString()} · {fmtSize(item.size)}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {item.archive_paths.map(archive => <AppendSource key={archive} id={item.id} roots={item.roots} relink={{ item, archive }} />)}
              <ConfirmDialog open={releaseId === item.id} title={item.name} message={t("append.confirmRelease", { size: fmtSize(item.zip_bytes ?? item.size) })}
                confirmLabel={t("append.release")} onConfirm={() => { setReleaseId(null); release.mutate(item); }} onCancel={() => setReleaseId(null)} />
              {item.archives > 0 && !item.released && <Button disabled={release.isPending || resume.isPending} onClick={() => setReleaseId(item.id)}>{t("append.release")}</Button>}
              <ConfirmDialog enterPrimary open={restoreId === item.id} title={item.name} message={t("append.restore", { size: fmtSize(item.restore_bytes ?? 0) })}
                confirmLabel={t("sessions.resume")} onConfirm={() => { setRestoreId(null); resume.mutate(item); }} onCancel={() => setRestoreId(null)} />
              <Button variant="danger-ghost" onClick={() => setDiscardId(item.id)}>{t("common.remove")}</Button>
              <ConfirmDialog open={discardId === item.id} title={item.name} danger message={t("sessions.discard")}
                confirmLabel={t("common.discardChanges")} onConfirm={() => discard.mutate(item)} onCancel={() => setDiscardId(null)} />
              <Button disabled={release.isPending || resume.isPending || discard.isPending} onClick={() => item.released ? setRestoreId(item.id) : resume.mutate(item)}>{t("sessions.resume")}</Button>
            </div>
          </div>
        ))}
      </section>}
      <FolderBrowser />
    </div>
  );

  const onlyAside = excluded.size > 0 && excluded.size === albums.data?.length;
  const hasAsideDraft = onlyAside && albums.data?.some(album => album.normalization_status);
  const closeButton = (
    <Button icon={X} variant="ghost" onClick={() => setConfirmClose(true)} disabled={close.isPending}>
      {t("workspace.closeWorkspace")}
    </Button>
  );
  const dialog = (
    <ConfirmDialog
      open={confirmClose}
      title={pending > 0 ? t("workspace.discardTheUnexported") : t("workspace.closeTheWorkspace")}
      message={<>
        {pending > 0
          ? t("workspace.unexportedMessage", { n: pending, albums: t("count.album", { n: w.unexported_changes?.albums ?? 0 }) })
          : t("workspace.theWorkspaceIs")}
        {hasAsideDraft && <p className="mt-2">{t("workspace.asideDraftWarning")}</p>}
      </>}
      confirmLabel={pending > 0 ? t("common.discardChanges") : t("workspace.closeWorkspace")}
      danger
      onConfirm={() => close.mutate()}
      onCancel={() => setConfirmClose(false)}
    />
  );

  if (w.status === "loading") {
    return (
      <div className="space-y-4">
        <LoadingView progress={w.progress} />
        <div className="text-center">{closeButton}</div>
        {dialog}
      </div>
    );
  }

  if (w.status === "error") {
    return (
      <div className="card mx-auto max-w-xl space-y-3 p-6">
        <h1 className="text-lg font-semibold text-red-700 dark:text-red-400">{t("workspace.loadingError")}</h1>
        <p className="text-sm">{t.msg(w.error)}</p>
        {closeButton}
        {dialog}
      </div>
    );
  }

  const matches = versions.data?.workspace_id === w.id && (albums.data?.length ?? 0) > 1 ? versions.data : undefined;
  const compare = new Map<number, () => void>();
  matches?.groups.forEach((g, index) => {
    for (const id of g.album_ids) if (!compare.has(id)) compare.set(id, () => setComparison(index));
  });
  const review = workspaceReviewItems(albums.data ?? []);
  const versionGroups = matches?.groups ?? [];
  const reviewCount = review.block.length + review.decision.length + versionGroups.length;
  const artistCredits = credits.data?.workspace_id === w.id ? credits.data : undefined;
  const pendingCredits = artistCredits?.pending ?? [];
  const pendingAlbumIds = new Set(pendingCredits.flatMap(credit => credit.tracks.map(track => track.album_id)));
  const creditAlbums = (albums.data ?? []).filter(album => pendingAlbumIds.has(album.id));
  const asideNotice = onlyAside && !showingAside ? (
    <div data-testid="only-set-aside">
      <EmptyState title={t("workspace.noActiveAlbums")} action={
        <div className="flex flex-wrap items-center justify-center gap-2">
          <Button icon={Eye} variant="primary" onClick={() => {
            if (search.missing) setSearch({});
            setShownFor(w.id ?? null);
          }}>{t("workspace.showAlbums")}</Button>
          {closeButton}
        </div>
      }>
        {t("workspace.onlyAside", { n: excluded.size })}
      </EmptyState>
    </div>
  ) : null;
  const asideToggle = excluded.size > 0 && (
    <Button size="sm" variant={showingAside ? "secondary" : "ghost"} icon={showingAside ? EyeOff : Eye}
      data-testid="toggle-set-aside" aria-pressed={showingAside}
      onClick={() => setShownFor(showingAside ? null : workspaceId ?? null)}>
      {t(showingAside ? "workspace.hideAside" : "workspace.showAside", { n: excluded.size })}
    </Button>
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("common.workspace")}
        subtitle={
          <>
            {t("workspace.workAreaLabel")}{" "}
            <span
              className="font-mono text-xs"
              data-testid="ws-source"
              title={w.source_roots && w.source_roots.length > 1 ? w.source_roots.join("\n") : undefined}
            >
              {w.source_roots && w.source_roots.length > 1
                ? t("workspace.selectedFoldersN", { n: w.source_roots.length })
                : (w.root_rel || w.name)}
            </span>
            {w.source_kind === "cue" && <Badge className="ml-1.5" data-testid="cue-badge">{t("cue.label")}</Badge>}
            {w.source_kind === "zip" && (
              <Badge className="ml-1.5 align-middle" title={t("workspace.theWorkspaceWorks")} data-testid="zip-badge">
                <Archive size={11} aria-hidden /> {t("common.zip")}
              </Badge>
            )}{" "}
            · {t("count.album", { n: w.album_count ?? 0 })} · {t("count.track", { n: w.track_count ?? 0 })}
          </>
        }
        actions={
          <>
            <UndoRedo />
            {w.id && <AppendSource key={w.id} id={w.id} roots={w.source_roots ?? [w.root_rel ?? ""]} />}
            {!w.assisted && <AutoSimulation />}
            <Button variant="ghost" disabled={!albums.isSuccess || suspend.isPending} onClick={() => setName(w.name ?? "")}>{t("sessions.pause")}</Button>
            {closeButton}
          </>
        }
      />
      {name !== null && <form className="card flex flex-wrap items-center gap-3 p-4" onSubmit={(event) => {
        event.preventDefault();
        if (!suspend.isPending) suspend.mutate(reviewCount);
      }}>
        <label>{t("sessions.name")} <input className="input" maxLength={160} value={name} onChange={(event) => setName(event.target.value)} /></label>
        <Button type="submit" disabled={suspend.isPending}>{t("sessions.save")}</Button>
        <Button type="button" onClick={() => setName(null)}>{t("common.cancel")}</Button>
        {suspend.error && <Alert tone="error">{suspend.error.message}</Alert>}
      </form>}
      <FlowSteps />
      {w.id != null && (w.intl_import_status === "pending" || w.intl_import_status === "skipped") && (
        <IntlImportReview key={`intl-import:${w.id}`} workspaceId={w.id} createdAt={w.created_at} status={w.intl_import_status} />
      )}
      {w.assisted && (
        <Alert tone="info" title={t("autoAssisted.handoff", { name: w.assisted.provider })} data-testid="assisted-workspace">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p>{t("autoAssisted.instructions")}</p>
              {w.assisted.reason && msgCode(w.assisted.reason) !== "versions.pending" && <p className="mt-1">{t.msg(w.assisted.reason)}</p>}
            </div>
            <AutoSimulation prepared />
          </div>
        </Alert>
      )}
      {w.warnings && w.warnings.length > 0 && (
        <Alert tone="warn" title={`${w.source_kind === "zip" ? t("count.warning", { n: w.warnings.length }) : t("workspace.unreadableFilesN", { n: w.warnings.length })}:`}>
          <ul className="mt-1 list-disc pl-5">
            {w.warnings.slice(0, 5).map((m, i) => (
              <li className="wrap-anywhere" key={i}>{t.msg(m)}</li>
            ))}
          </ul>
        </Alert>
      )}
      {!!bulkJob.data?.items.length && !bulkJob.data.running && (bulkJob.data.summary.proposals > 0 || bulkJob.data.summary.needs_look > 0) && (
        <Button size="sm" onClick={() => setSearch({ bulkfill: "1" })} data-testid="reopen-bulk-results">
          {t("bulkFill.reviewResults")} · {bulkJob.data.summary.proposals}
        </Button>
      )}
      {w.id != null && <LibraryNotice key={view} hints={hints} review={view === "review"} albums={albums.data ?? []} />}
      {versions.error && <Alert tone="warn">{t("versions.failed")}</Alert>}
      {view !== "review" && versionGroups.length > 0 && (
        <Alert tone="warn" data-testid="versions-notice">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {t("versions.notice", { n: compare.size })}
              {versionGroups.every(group => group.titles_now_match) && ` ${t("versions.titlesNowMatch")}`}
            </span>
            <Button size="sm" onClick={() => setComparison(0)} data-testid="compare-versions">{t("versions.compare")}</Button>
          </div>
        </Alert>
      )}
      {matches && versionGroups.length > 0 && comparison !== null && <Suspense fallback={null}><VersionComparison continueReview key={w.id} albums={albums.data ?? []} data={matches}
            initial={comparison} onClose={() => setComparison(null)} /></Suspense>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented
          label={t("workspace.workspaceView")}
          idPrefix="ws-view"
          value={view}
          onChange={setView}
          items={[
            { value: "albums", label: t("workspace.byAlbum") },
            { value: "tracks", label: t("workspace.allTracks") },
            { value: "review", label: reviewCount > 0 ? t("workspaceReview.tabWithCount", { n: reviewCount }) : t("workspaceReview.tab") },
          ]}
        />
        <div className="min-w-0 max-w-full" ref={setFlowSlot} />
      </div>
      <TabPanel idPrefix="ws-view" value="albums" active={view === "albums"}>
        {asideNotice ?? (
          <AlbumList relatedIds={hints.ids} asideToggle={asideToggle} hiddenAlbums={hiddenAlbums} key={w.id} workspaceId={w.id} compare={compare} flowSlot={flowSlot} missing={search.missing}
            onClearMissing={() => setSearch({})} artistCredits={artistCredits} />
        )}
      </TabPanel>
      <TabPanel idPrefix="ws-view" value="tracks" active={view === "tracks"}>
        {asideNotice ?? (
          <Suspense
            fallback={
              <Loading />
            }
          >
            <AllTracksView asideToggle={asideToggle} hiddenAlbums={hiddenAlbums} flowSlot={flowSlot} />
          </Suspense>
        )}
      </TabPanel>
      <TabPanel idPrefix="ws-view" value="review" active={view === "review"}>
        {albums.isLoading ? (
          <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
            <Spinner /> {t("workspace.loadingAlbums")}
          </p>
        ) : albums.error ? (
          <Alert tone="error">{albums.error.message}</Alert>
        ) : (
          <>
            {pendingCredits.length > 0 && w.id != null && (
              <div className="card mb-4 space-y-3 p-3 text-sm">
                <p>{t("artistCredits.pending", { n: pendingCredits.length })}</p>
                <ul className="max-h-48 space-y-1 overflow-auto">
                  {creditAlbums.map(album => (
                    <li key={album.id}>
                      <Link className="link" to="/album/$albumId" params={{ albumId: String(album.id) }}
                        search={{ review: "normalize", field: "artists" }} onClick={() => rememberAlbumOrder(w.id!, creditAlbums)}>
                        {t("workspace.normalize")} · {albumTitle(album)} {album.artist && `· ${album.artist}`}
                      </Link>
                    </li>
                  ))}
                </ul>
                <Button size="sm" variant="ghost" onClick={() => setCreditReview(w.id!)}>{t("artistCredits.bulk")}</Button>
              </div>
            )}
            <WorkspaceReview workspaceId={w.id} flowSlot={flowSlot} albums={albums.data ?? []} review={review}
              versions={versionGroups} onCompare={setComparison} />
          </>
        )}
      </TabPanel>
      {creditReview != null && creditReview === w.id && (
        <Suspense fallback={null}><WorkspaceArtistCreditReview workspaceId={creditReview} albums={albums.data ?? []}
          credits={pendingCredits}
          onClose={() => setCreditReview(null)} /></Suspense>
      )}
      {dialog}
      {search.bulkfill === "1" && <Suspense fallback={null}><BulkFillReview open onClose={() => setSearch(search.missing ? { missing: search.missing } : {})} /></Suspense>}
      {search.coverage === "1" && <Suspense fallback={null}><TagCoverageDialog
        open
        onClose={() => setSearch(search.missing ? { missing: search.missing } : {})}
        onPick={(tag) => {
          // the filter lives in the By album list: show it
          void navigate({ to: "/", search: { missing: tag }, replace: true,
            state: { workspaceView: { id: w.id!, view: "albums" } } });
        }}
      /></Suspense>}
    </div>
  );
}

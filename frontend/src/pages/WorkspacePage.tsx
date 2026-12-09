import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Archive, ArrowRight, AudioLines, ChevronDown, GitMerge, Mic2, Play, ShieldCheck, X } from "lucide-react";
import { Suspense, lazy, useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary, PipelineRequest, Progress as LoadProgress } from "../api/types";
import { MergeDialog } from "../components/AlbumDialogs";
import { LyricsDialog } from "../components/LyricsDialog";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Cover } from "../components/Cover";
import { AlbumStatus } from "../components/AlbumStatus";
import { isBlocked } from "../components/statusModel";
import { MenuHeading, MenuItem, Popover, anchorOf, type Anchor } from "../components/Popover";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { useIntegrityCheck } from "../hooks/useIntegrity";
import { PipelineDialog } from "../components/PipelineDialog";
import { ProviderPicker, useProviders } from "../components/ProviderPicker";
import { UndoRedo } from "../components/UndoRedo";
import { usePersistentState } from "../hooks/usePersistentState";
import { useTrackActions } from "../hooks/useTrackActions";
import { albumTitle, fmtSize, formatDuration } from "../lib";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { FlowSteps } from "../components/FlowSteps";
import { PageHeader } from "../components/ui/PageHeader";
import { Progress } from "../components/ui/Progress";
import { Spinner } from "../components/ui/Spinner";
import { Segmented, TabPanel } from "../components/ui/Tabs";
import { FolderBrowser } from "./FolderBrowser";
import { usePurchases } from "../components/PurchaseList";
import { markWorkspaceClosed, useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { labelMap, useT } from "../i18n";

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
        {progress && progress.stage === "extracting" && progress.total > 0 ? ` — ${fmtSize(progress.done)} / ${fmtSize(progress.total)}` : ""}
      </p>
      <Progress done={progress?.done ?? 0} total={pct === null ? 0 : progress?.total} />
    </div>
  );
}

function AlbumRow({ a, checked, onToggle }: { a: AlbumSummary; checked: boolean; onToggle: () => void }) {
  const t = useT();
  const sourceFormats = a.source_formats.filter((f) => f !== "FLAC");
  const subtitle = [
    a.artist ?? t("workspace.unknownArtist"),
    a.year,
    t("count.track", { n: a.track_count }) + (a.disc_count > 1 ? ` · ${t("workspace.discsN", { n: a.disc_count })}` : ""),
    t.msg(a.format) + (sourceFormats.length > 0 ? ` (${t("status.fromFormat", { format: sourceFormats.join(", ") })})` : ""),
    formatDuration(a.duration),
    a.unexported_changes > 0 ? t("status.unexportedChanges", { n: a.unexported_changes }) : null,
  ].filter(Boolean);
  return (
    <tr className="border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/50" data-album-id={a.id}>
      <td className="px-3 py-2">
        <input type="checkbox" checked={checked} onChange={onToggle} aria-label={t("tools.selectNamed", { name: albumTitle(a) })} />
      </td>
      <td className="px-3 py-2">
        <Cover albumId={a.id} has={a.cover !== null} />
      </td>
      <td className="min-w-0 px-3 py-2">
        <Link to="/album/$albumId" params={{ albumId: String(a.id) }} className="link font-medium">
          {albumTitle(a)}
        </Link>
        <div className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="album-subtitle">
          {subtitle.join(" · ")}
        </div>
      </td>
      <td className="px-3 py-2">
        <ProviderPicker album={a} />
      </td>
      <td className="px-3 py-2">
        <AlbumStatus album={a} density="cell" />
      </td>
    </tr>
  );
}

function AlbumList() {
  const t = useT();
  const qc = useQueryClient();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const providers = useProviders();
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const actions = useTrackActions();
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [merge, setMerge] = useState(false);
  const [menu, setMenu] = useState<Anchor | null>(null);
  const [assignMenu, setAssignMenu] = useState<Anchor | null>(null);
  const integrity = useIntegrityCheck();
  const analysis = useAnalysisRun();
  const [lyricsOpen, setLyricsOpen] = useState(false);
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
  const list = albums.data ?? [];
  if (list.length === 0) return <EmptyState title={t("workspace.noFlacFiles")} />;
  const scope = picked.size > 0 ? { album_ids: [...picked] } : { all: true };
  // the primary button follows the workflow (UX review 2, A): pipeline while some album has not been
  // processed, then the export; buttons keep their place, only the style changes
  const pending = list.filter((a) => a.pipeline_pending);
  const blocked = list.filter(isBlocked);
  const ready = list.length - blocked.length;
  const stage: "pipeline" | "export" = pending.length > 0 ? "pipeline" : "export";
  const pipelineIds = picked.size > 0 ? [...picked] : (pending.length > 0 ? pending : list).map((a) => a.id);
  const exportLabel = blocked.length > 0 && stage === "export" ? t("workspace.exportReadyN", { n: ready }) : stage === "export" ? t("workspace.goToExportReady", { n: ready }) : t("workspace.goToExport");
  const allPicked = picked.size === list.length;
  return (
    <div className="space-y-3">
      {/* two zones: selection | actions (flow: pipeline, then export); buttons never move, only the primary changes */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2" data-testid="albums-toolbar">
        {picked.size > 0 ? (
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 text-sm" data-zone="selection">
          <span className="min-w-[6.5rem] tabular-nums" data-testid="selection-count">
            {t("count.selectedM", { n: picked.size })}
          </span>
          <Button size="sm" icon={X} onClick={() => setPicked(new Set())}>
            {t("workspace.deselect")}
          </Button>
          <Button size="sm" icon={GitMerge} disabled={picked.size < 2} onClick={() => setMerge(true)} data-testid="merge-albums">
            {t("workspace.merge")}
          </Button>
          <Button size="sm" disabled={assign.isPending} aria-haspopup="menu" data-testid="assign-provider" onClick={(e) => setAssignMenu(anchorOf(e.currentTarget))}>
            {t("workspace.assignProvider")} <ChevronDown size={14} aria-hidden />
          </Button>
        </div>
        ) : (
          <div className="flex-1" />
        )}
        <div className="ml-auto flex shrink-0 flex-wrap items-center gap-2" data-zone="actions">
          <Button icon={ShieldCheck} aria-haspopup="menu" data-testid="controls-button" onClick={(e) => setMenu(anchorOf(e.currentTarget))}>
            {t("workspace.controls")} <ChevronDown size={14} aria-hidden />
          </Button>
          <Button variant={stage === "pipeline" ? "primary" : "secondary"} icon={Play} data-testid="run-pipeline" onClick={() => setRequest({ album_ids: pipelineIds })}>
            {picked.size > 0 ? t("workspace.runPipelineSelected", { n: picked.size }) : pending.length > 0 ? t("workspace.runPipelinePending", { n: pending.length }) : t("workspace.runPipelineOn")}
          </Button>
          <Link to="/export" search={blocked.length > 0 && stage === "export" ? { exclude: blocked.map((a) => a.id).join(",") } : {}} className={`btn ${stage === "export" ? "btn-primary" : ""}`} data-testid="go-export" title={t("workspace.nextStepWrite")}>
            {exportLabel} <ArrowRight size={16} aria-hidden />
          </Link>
        </div>
      </div>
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
      {menu && (
        <Popover anchor={menu} onClose={() => setMenu(null)} className="min-w-72 py-1" label={t("workspace.controls")}>
          <MenuHeading>{picked.size > 0 ? t("workspace.onAlbumsSelectedN", { n: picked.size }) : t("workspace.onAllAlbums")}</MenuHeading>
          <MenuItem onClick={() => (setMenu(null), integrity.mutate(scope))}>
            <ShieldCheck size={14} aria-hidden /> {t("common.startIntegrityCheck")}
          </MenuItem>
          <MenuItem onClick={() => (setMenu(null), analysis.mutate(scope))}>
            <AudioLines size={14} aria-hidden /> {t("common.startAnalysis")}
          </MenuItem>
          <MenuItem onClick={() => (setMenu(null), setLyricsOpen(true))}>
            <Mic2 size={14} aria-hidden /> {t("lyrics.menu")}
          </MenuItem>
          <p className="max-w-72 px-3 py-1 text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.readOnlyFlac")}</p>
        </Popover>
      )}
      <div className="card relative">
        <table className="w-full table-fixed text-left text-sm">
          <colgroup>
            <col className="w-10" />
            <col className="w-20" />
            <col />
            <col className="w-52" />
            <col className="w-56" />
          </colgroup>
          <thead className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
            <tr>
              <th className="px-3 py-2 font-medium">
                <input type="checkbox" checked={allPicked} onChange={() => setPicked(allPicked ? new Set() : new Set(list.map((a) => a.id)))} aria-label={t("workspace.selectAllAlbums")} data-testid="select-all-albums" />
              </th>
              <th className="px-3 py-2 font-medium">
                <span className="sr-only">{t("common.cover")}</span>
              </th>
              <th className="px-3 py-2 font-medium">{t("common.album")}</th>
              <th className="px-3 py-2 font-medium">{t("common.provider")}</th>
              <th className="px-3 py-2 font-medium">{t("status.column")}</th>
            </tr>
          </thead>
          <tbody>
            {list.map((a) => (
              <AlbumRow
                key={a.id}
                a={a}
                checked={picked.has(a.id)}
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
      <LyricsDialog open={lyricsOpen} onClose={() => setLyricsOpen(false)} albumIds={[...picked]} />
      <PipelineDialog request={request} title={t("workspace.runPipelineOnAllAlbums")} onClose={() => setRequest(null)} />
      <MergeDialog open={merge} initialIds={[...picked]} actions={actions} onClose={() => setMerge(false)} onDone={() => setPicked(new Set())} />
    </div>
  );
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
  const [confirmClose, setConfirmClose] = useState(false);
  const refresh = () => {
    void qc.invalidateQueries();
  };
  const pending = ws.data?.unexported_changes?.tracks ?? 0;
  const close = useMutation({
    // with unexported changes the user has just confirmed "Scarta le modifiche" (DESIGN 14.1)
    mutationFn: () => api.closeWorkspace(pending > 0),
    onSuccess: () => {
      setConfirmClose(false);
      markWorkspaceClosed(qc);
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      refresh();
    },
  });
  const [view, setView] = usePersistentState<"albums" | "tracks">("flacflow.viewMode", "albums");
  const waiting = usePurchases().data?.count ?? 0;

  if (ws.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  if (ws.error) return <Alert tone="error">{t("workspace.backendUnreachable", { message: ws.error.message })}</Alert>;
  const w = ws.data;
  if (!w || w.status === "empty") return <FolderBrowser />;

  const closeButton = (
    <Button icon={X} variant="ghost" onClick={() => setConfirmClose(true)} disabled={close.isPending}>
      {t("workspace.closeWorkspace")}
    </Button>
  );
  const dialog = (
    <ConfirmDialog
      open={confirmClose}
      title={pending > 0 ? t("workspace.discardTheUnexported") : t("workspace.closeTheWorkspace")}
      message={
        pending > 0
          ? t("workspace.unexportedMessage", { n: pending, albums: t("count.album", { n: w.unexported_changes?.albums ?? 0 }) })
          : t("workspace.theWorkspaceIs")
      }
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

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("common.workspace")}
        subtitle={
          <>
            {t("workspace.workAreaLabel")} <span className="font-mono text-xs" data-testid="ws-source">{w.root_rel || w.name}</span>
            {w.source_kind === "zip" && (
              <Badge tone="info" className="ml-1.5 align-middle" title={t("workspace.theWorkspaceWorks")} data-testid="zip-badge">
                <Archive size={11} aria-hidden /> {t("common.zip")}
              </Badge>
            )}{" "}
            · {t("count.album", { n: w.album_count ?? 0 })} · {t("count.track", { n: w.track_count ?? 0 })}
          </>
        }
        actions={
          <>
            <UndoRedo />
            {closeButton}
          </>
        }
      />
      <FlowSteps />
      {waiting > 0 && (
        <Alert tone="info" data-testid="purchases-waiting">
          {t("purchases.openWorkspaceInfo", { n: waiting })}
        </Alert>
      )}
      {w.warnings && w.warnings.length > 0 && (
        <Alert tone="warn" title={`${w.source_kind === "zip" ? t("count.warning", { n: w.warnings.length }) : t("workspace.unreadableFilesN", { n: w.warnings.length })}:`}>
          <ul className="mt-1 list-disc pl-5">
            {w.warnings.slice(0, 5).map((m, i) => (
              <li key={i}>{t.msg(m)}</li>
            ))}
          </ul>
        </Alert>
      )}
      <Segmented
        label={t("workspace.workspaceView")}
        idPrefix="ws-view"
        value={view}
        onChange={setView}
        items={[
          { value: "albums", label: t("workspace.byAlbum") },
          { value: "tracks", label: t("workspace.allTracks") },
        ]}
      />
      <TabPanel idPrefix="ws-view" value="albums" active={view === "albums"}>
        <AlbumList />
      </TabPanel>
      <TabPanel idPrefix="ws-view" value="tracks" active={view === "tracks"}>
        <Suspense
          fallback={
            <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
              <Spinner /> {t("common.loading")}
            </p>
          }
        >
          <AllTracksView />
        </Suspense>
      </TabPanel>
      {dialog}
    </div>
  );
}

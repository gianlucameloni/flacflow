import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Archive, ArrowRight, AudioLines, Check, ChevronDown, FolderOpen, GitMerge, Image as ImageIcon, Play, ShieldCheck, X } from "lucide-react";
import { Suspense, lazy, useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary, PipelineRequest, Progress as LoadProgress } from "../api/types";
import { MergeDialog } from "../components/AlbumDialogs";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Cover } from "../components/Cover";
import { AnalysisCompact, DestCheckCompact, IntegrityCompact, WarningsCompact } from "../components/AlbumStatusCells";
import { AlbumBadges, SourceBadges } from "../components/AlbumBadges";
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
import { PageHeader } from "../components/ui/PageHeader";
import { Progress } from "../components/ui/Progress";
import { Spinner } from "../components/ui/Spinner";
import { Segmented, TabPanel } from "../components/ui/Tabs";
import { FolderBrowser } from "./FolderBrowser";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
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

function CoverCell({ a }: { a: AlbumSummary }) {
  const t = useT();
  return (
    <div className="flex flex-col items-start gap-0.5">
      <Cover albumId={a.id} has={a.cover !== null} />
      {a.cover === "file" ? (
        <Badge tone="warn" title={t("workspace.theCoverIs")} data-testid="cover-folder">
          <FolderOpen size={11} aria-hidden /> {t("workspace.folder")}
        </Badge>
      ) : a.cover === "embedded" ? (
        <Badge title={t("workspace.coverEmbeddedIn")} data-testid="cover-embedded">
          <ImageIcon size={11} aria-hidden /> {t("workspace.embedded")}
        </Badge>
      ) : null}
    </div>
  );
}

function AlbumRow({ a, checked, onToggle }: { a: AlbumSummary; checked: boolean; onToggle: () => void }) {
  const t = useT();
  return (
    <tr className="border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/50" data-album-id={a.id}>
      <td className="px-3 py-2">
        <input type="checkbox" checked={checked} onChange={onToggle} aria-label={t("tools.selectNamed", { name: albumTitle(a) })} />
      </td>
      <td className="px-3 py-2">
        <CoverCell a={a} />
      </td>
      <td className="px-3 py-2">
        <Link to="/album/$albumId" params={{ albumId: String(a.id) }} className="link font-medium">
          {albumTitle(a)}
        </Link>
        <div className="text-xs text-zinc-500 dark:text-zinc-400">{a.folder_rel}</div>
        <AlbumBadges album={a} dest={false} />
      </td>
      <td className="min-w-[9rem] px-3 py-2">{a.artist ?? <span className="text-zinc-500 dark:text-zinc-400">—</span>}</td>
      <td className="px-3 py-2">{a.year ?? <span className="text-zinc-500 dark:text-zinc-400">—</span>}</td>
      <td className="px-3 py-2 whitespace-nowrap">
        {t("count.track", { n: a.track_count })}
        {a.disc_count > 1 && <span className="text-zinc-500 dark:text-zinc-400"> · {t("workspace.discsN", { n: a.disc_count })}</span>}
        <div className="text-xs text-zinc-500 dark:text-zinc-400">{formatDuration(a.duration)}</div>
      </td>
      <td className="px-3 py-2">
        <span className="whitespace-nowrap">{t.msg(a.format)}</span>
        <SourceBadges album={a} />
      </td>
      <td className="px-3 py-2">
        <ProviderPicker album={a} />
      </td>
      <td className="px-2 py-2 text-center">
        <IntegrityCompact a={a} />
      </td>
      <td className="px-2 py-2 text-center">
        <AnalysisCompact a={a} />
      </td>
      <td className="px-2 py-2 text-center">
        <WarningsCompact a={a} />
      </td>
      <td className="px-2 py-2">
        <DestCheckCompact a={a} />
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
  const [bulk, setBulk] = useState("");
  const actions = useTrackActions();
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [merge, setMerge] = useState(false);
  const [menu, setMenu] = useState<Anchor | null>(null);
  const integrity = useIntegrityCheck();
  const analysis = useAnalysisRun();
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
  const nSuggest = list.filter((a) => a.suggested_provider_id !== null && a.suggested_provider_id !== a.provider_id).length;
  const scope = picked.size > 0 ? { album_ids: [...picked] } : { all: true };
  return (
    <div className="space-y-3">
      {/* three zones: provider assignment | selection | actions (flow: pipeline, then export) */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2" data-testid="albums-toolbar">
        <div className="flex min-w-0 basis-full flex-wrap items-center gap-2 min-[1500px]:flex-1 min-[1500px]:basis-0" data-zone="providers">
          <Button
            icon={Check}
            disabled={nSuggest === 0 || assign.isPending}
            onClick={() => assign.mutate({ use_suggestions: true })}
            title={t("workspace.assignEachAlbum")}
          >
            {t("workspace.acceptSuggestions", { n: nSuggest })}
          </Button>
          <select className="select w-auto" value={bulk} onChange={(e) => setBulk(e.target.value)} aria-label={t("workspace.providerForAll")}>
            <option value="">{t("workspace.provider")}</option>
            {(providers.data?.providers ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <Button disabled={bulk === ""  || assign.isPending} onClick={() => assign.mutate({ provider_id: Number(bulk) })}>
            {t("workspace.assignToAll")}
          </Button>
        </div>
        <div className="flex shrink-0 items-center gap-2 text-sm" data-zone="selection">
          <span className="min-w-[6.5rem] text-right tabular-nums" data-testid="selection-count">
            {t("count.selectedM", { n: picked.size })}
          </span>
          <Button size="sm" icon={X} disabled={picked.size === 0} onClick={() => setPicked(new Set())}>
            {t("workspace.deselect")}
          </Button>
          <Button size="sm" icon={GitMerge} disabled={picked.size < 2} onClick={() => setMerge(true)} data-testid="merge-albums">
            {t("workspace.merge")}
          </Button>
        </div>
        <div className="ml-auto flex shrink-0 flex-wrap items-center gap-2" data-zone="actions">
          <Button icon={ShieldCheck} aria-haspopup="menu" data-testid="controls-button" onClick={(e) => setMenu(anchorOf(e.currentTarget))}>
            {t("workspace.controls")} <ChevronDown size={14} aria-hidden />
          </Button>
          <Button variant="primary" icon={Play} onClick={() => setRequest(picked.size > 0 ? { album_ids: [...picked] } : { album_ids: list.map((a) => a.id) })}>
            {picked.size > 0 ? t("workspace.runPipelineSelected", { n: picked.size }) : t("workspace.runPipelineOn")}
          </Button>
          <Link to="/export" className="btn" data-testid="go-export" title={t("workspace.nextStepWrite")}>
            {t("workspace.goToExport")} <ArrowRight size={16} aria-hidden />
          </Link>
        </div>
      </div>
      {menu && (
        <Popover anchor={menu} onClose={() => setMenu(null)} className="min-w-72 py-1" label={t("workspace.controls")}>
          <MenuHeading>{picked.size > 0 ? t("workspace.onAlbumsSelectedN", { n: picked.size }) : t("workspace.onAllAlbums")}</MenuHeading>
          <MenuItem onClick={() => (setMenu(null), integrity.mutate(scope))}>
            <ShieldCheck size={14} aria-hidden /> {t("common.startIntegrityCheck")}
          </MenuItem>
          <MenuItem onClick={() => (setMenu(null), analysis.mutate(scope))}>
            <AudioLines size={14} aria-hidden /> {t("common.startAnalysis")}
          </MenuItem>
          <p className="max-w-72 px-3 py-1 text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.readOnlyFlac")}</p>
        </Popover>
      )}
      <div className="card relative overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
            <tr>
              <th className="px-3 py-2 font-medium">
                <span className="sr-only">{t("workspace.selection")}</span>
              </th>
              <th className="px-3 py-2 font-medium">
                <span className="sr-only">{t("common.cover")}</span>
              </th>
              <th className="px-3 py-2 font-medium">{t("common.album")}</th>
              <th className="min-w-[9rem] px-3 py-2 font-medium">{t("workspace.artist")}</th>
              <th className="px-3 py-2 font-medium">{t("workspace.year")}</th>
              <th className="px-3 py-2 font-medium">{t("workspace.tracks")}</th>
              <th className="px-3 py-2 font-medium">{t("common.format")}</th>
              <th className="px-3 py-2 font-medium">{t("common.provider")}</th>
              <th className="px-2 py-2 text-center font-medium" title={t("workspace.fileIntegrityFlac")}>{t("workspace.integrity")}</th>
              <th className="px-2 py-2 text-center font-medium" title={t("workspace.spectralAnalysis")}>{t("common.analysis")}</th>
              <th className="px-2 py-2 text-center font-medium" title={t("workspace.tagWarningsAnd")}>{t("workspace.warnings")}</th>
              <th className="px-2 py-2 font-medium" title={t("workspace.destinationCheckWhat")}>{t("workspace.destinations")}</th>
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
      qc.removeQueries({ queryKey: ["albums"] });
      qc.removeQueries({ queryKey: ["album-tracks"] });
      refresh();
    },
  });
  const [view, setView] = usePersistentState<"albums" | "tracks">("flacflow.viewMode", "albums");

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
    <Button icon={X} variant="danger-ghost" onClick={() => setConfirmClose(true)} disabled={close.isPending}>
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

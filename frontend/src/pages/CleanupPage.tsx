import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, useLocation, useNavigate } from "@tanstack/react-router";
import { AlertTriangle, Archive, ArrowLeft, Check, ChevronDown, ChevronRight, Clock, RefreshCw, Folder, Info, MinusCircle, Settings, Trash2, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { previewId, readPreview } from "../api/preview";
import type { ArchiveGroup, ArchiveGroupChoice, ArchiveKeepFrom, CleanupAlbumStatus, CleanupJobState, CleanupPreview, ConflictPolicy, ExportRun } from "../api/types";
import { AutoModeSuggestion } from "../components/AutoModeSuggestion";
import { CleanupReportView } from "../components/CleanupReportView";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { ExportFolderPicker } from "../components/ExportFolderPicker";
import { FlowSteps } from "../components/FlowSteps";
import { KeepFromSelect } from "../components/KeepFromSelect";
import { toast } from "../components/Toast";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { Progress } from "../components/ui/Progress";
import { Section } from "../components/ui/Section";
import { Spinner } from "../components/ui/Spinner";
import { useFlowStatus } from "../hooks/useFlowStatus";
import { usePersistentState } from "../hooks/usePersistentState";
import { markWorkspaceClosed, WORKSPACE_KEYS } from "../hooks/useWorkspaceLoaded";
import { fmtSize } from "../lib";
import { labelMap, msgCode, useT } from "../i18n";
import { Loading, QueryState } from "../components/ui/QueryState";

type Mode = "keep" | "archive" | "delete";
const LABEL = labelMap<Mode>("cleanupMode");
/** more albums than this: the tables get a filter and the archive groups start collapsed */
const MANY = 10;
type GroupChange = Omit<ArchiveGroupChoice, "id">;

type Block = CleanupPreview["blocked"][number];
const metadataCodes = new Set(["cleanup.source_metadata", "cleanup.reused_metadata", "cleanup.verified_metadata"]);

function BlockDetails({ block }: { block: Block }) {
  const t = useT();
  const detailed = new Set(block.metadata_losses?.map(loss => loss.path));
  const otherFiles = block.files?.filter(path => !detailed.has(path)) ?? [];
  return (
    <div className="mt-1 [overflow-wrap:anywhere]">
      {t.msg(block.reason)}
      {block.metadata_losses?.map(({ path, tags, pictures }) => (
        <div key={path} className="mt-1">
          {block.files?.length !== 1 && <div className="font-mono">{path}</div>}
          <ul className="ml-4 list-disc">
            {Object.entries(tags).map(([tag, n]) => (
              <li key={tag}><code>{tag}</code> · {t("cleanup.missingValues", { n })}</li>
            ))}
            {Object.entries(pictures).map(([type, n]) => (
              <li key={type}>
                {type === "3" ? t("cleanup.frontCover") : type === "4" ? t("cleanup.backCover") : t("cleanup.pictureType", { type })}
                {" · "}{t("cleanup.missingPictures", { n })}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {(block.files?.length ?? 0) > 1 && otherFiles.length > 0 && (
        <ul className="ml-4 list-disc">{otherFiles.map((path) => <li key={path}>{path}</li>)}</ul>
      )}
    </div>
  );
}

function BlockStatus({ block }: { block: Block }) {
  const t = useT();
  return (
    <>
      {block.export_verified && <span className="text-green-700 dark:text-green-400">{t("cleanup.statusReady")}</span>}
      <details className="text-(--warning)">
        <summary className="cursor-pointer">
          {t("cleanup.deleteBlockedLabel")}
          {metadataCodes.has(msgCode(block.reason)) && <> · {t("cleanup.metadataMissing")}</>}
          <span className="ml-2 underline">{t("cleanup.detailsLabel")}</span>
        </summary>
        <BlockDetails block={block} />
      </details>
    </>
  );
}

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Step 3 of the flow: what happens to the sources of the exported albums (DESIGN 18.7). */
export function CleanupPage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader title={t("common.cleanup")} subtitle={t("export.afterTheExport")} />
      <FlowSteps />
      <CleanupFlow />
    </div>
  );
}

function CleanupFlow() {
  const t = useT();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const flow = useFlowStatus();
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: ws.data?.status === "loaded" });
  const job = useQuery({
    queryKey: ["cleanup-job"],
    queryFn: api.cleanupJob,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const [, setLastMode] = usePersistentState<Mode | null>("flacflow.cleanupMode", null);
  const [lastCopyOnly, setLastCopyOnly] = usePersistentState("flacflow.archiveCopyOnly", false);
  const [dismissed, setDismissed] = useState(false);
  // a job seen running here: its end is handled once (toast, caches, purchases) and its report stays on screen
  const watching = useRef(false);
  const [watched, setWatched] = useState(false);
  const j = job.data;
  const latest = runs.data?.[0];
  useEffect(() => {
    if (!j) return;
    if (j.running) {
      watching.current = true;
      setWatched(true);
      return;
    }
    if (!watching.current || (j.phase !== "done" && j.phase !== "error")) return;
    watching.current = false;
    if (j.phase === "error" || !j.report) {
      toast(j.error ? t.msg(j.error) : t("cleanup.failedTitle"), "error");
      void qc.invalidateQueries({ queryKey: ["cleanup-preview"] });
      return;
    }
    const r = j.report;
    if (j.mode && j.mode !== "delete") setLastMode(j.mode); // never preselect the destructive choice
    if (j.mode === "archive" && r.errors.length === 0) setLastCopyOnly(!!r.copy_only);
    // the run (and its cleanup preview) may be gone with the workspace: do not ask for them again
    if (r.workspace_closed) markWorkspaceClosed(qc);
    void qc.invalidateQueries({ predicate: (q) => !(r.workspace_closed && [...WORKSPACE_KEYS, "export-run"].includes(String(q.queryKey[0]))) && q.queryKey[0] !== "cleanup-preview" && q.queryKey[0] !== "cleanup-job" });
    toast(r.workspace_closed ? t("export.cleanupDoneOpenNext") : t("export.cleanupDone"));
    if (r.workspace_closed) {
      // Refresh the purchase list after applying the cleanup.
      void api.checkPurchases().then((v) => qc.setQueryData(["purchases"], v)).catch(() => undefined);
    }
  }, [j, qc, t, setLastMode, setLastCopyOnly]);
  // the workspace went away while this page follows a job still marked running: read the job's final state now
  const wsGone = ws.data !== undefined && ws.data.status !== "loaded";
  useEffect(() => {
    if (wsGone && watched && j?.running) void qc.invalidateQueries({ queryKey: ["cleanup-job"] });
  }, [wsGone, watched, j?.running, qc]);

  if (!job.data || !ws.data || !flow.ready) return <QueryState of={[job, ws, ...flow.queries]} />;
  const mine = !!j && j.run_id !== null && (j.running || (watched || j.run_id === latest?.id) && (j.phase === "done" || j.phase === "error"));
  if (mine && j && j.phase === "done" && j.report) return <CleanupDone job={j} onContinue={() => void navigate({ to: "/" })} />;
  if (mine && j && j.phase === "error" && !dismissed)
    return (
      <div className="space-y-3" data-testid="cleanup-failed-job">
        <Alert tone="error" title={t("cleanup.failedTitle")}>{j.error ? t.msg(j.error) : ""}</Alert>
        <Button onClick={() => setDismissed(true)}>{t("cleanup.tryAgain")}</Button>
      </div>
    );
  // a cleanup followed on this page closes the workspace as it ends: the workspace event can arrive before the job's
  // final state, so wait for the job's report here instead of leaving (the report must stay on screen)
  if (ws.data?.status !== "loaded" && watched && !(j && !j.running && (j.phase === "done" || j.phase === "error"))) return <Loading />;
  // nothing to clean without a workspace: the Workspace page offers the purchases and the folder browser
  if (ws.data?.status !== "loaded") return <Navigate to="/" replace />;
  if (!flow.toClean || !latest)
    return (
      <div data-testid="cleanup-unavailable">
        <EmptyState title={t("cleanup.unavailableTitle")} action={<Link to="/export" className="btn btn-primary">{t("cleanup.goToExport")}</Link>}>
          {t("cleanup.unavailableText")}
        </EmptyState>
      </div>
    );
  return <CleanupForm key={latest.id} scope={JSON.stringify([ws.data.id, ws.data.created_at, latest.id])} runId={latest.id} job={mine && j && j.running ? j : null} lastCopyOnly={lastCopyOnly} onStarted={(s) => { watching.current = true; setWatched(true); setDismissed(false); qc.setQueryData(["cleanup-job"], s); }} />;
}

function CleanupDone({ job, onContinue }: { job: CleanupJobState; onContinue: () => void }) {
  const t = useT();
  return (
    <div className="space-y-3" data-testid="cleanup-report">
      <Section title={t("cleanup.reportTitle")} subtitle={job.report?.copy_only ? t("cleanup.copyOriginals") : LABEL[job.mode ?? "keep"]} testId="cleanup-step-report">
        <CleanupReportView report={job.report!} />
      </Section>
      <div className="flex justify-end">
        <Button variant="primary" onClick={onContinue} data-testid="cleanup-continue">
          {t("cleanup.continue")}
        </Button>
      </div>
    </div>
  );
}

// The table headers stay available to screen readers when narrow rows stack.
function MobileColumn({ label }: { label: string }) {
  return <span aria-hidden className="block text-xs text-zinc-600 sm:hidden dark:text-zinc-300">{label}</span>;
}

function StatusIcon({ status, copyOnly }: { status: CleanupAlbumStatus | "waiting"; copyOnly: boolean }) {
  const t = useT();
  const label = status === "skipped" && copyOnly ? t("cleanup.copySkipped") : t.dyn("cleanup.status", status);
  const icon =
    status === "running" ? (
      <Spinner size={13} />
    ) : status === "done" ? (
      <Check size={14} aria-hidden className="text-green-700 dark:text-green-400" />
    ) : status === "skipped" ? (
      <MinusCircle size={14} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
    ) : status === "failed" ? (
      <XCircle size={14} aria-hidden className="text-red-700 dark:text-red-400" />
    ) : (
      <Clock size={14} aria-hidden className="text-zinc-400" />
    );
  return (
    <span className="inline-flex items-center gap-1" data-testid="album-status" data-status={status}>
      {icon} <span>{label}</span>
    </span>
  );
}

function usePreviewRequest(kind: "cleanup" | "archive", scope: string, previous?: string) {
  const sharedKey = useRef(previous);
  const [id, setId] = useState("");
  async function track<T,>(signal: AbortSignal, load: (key: string) => Promise<T>) {
    const key = sharedKey.current ?? previewId(kind, scope);
    sharedKey.current = undefined;
    setId(key);
    // Detaching the page only closes the connection. Stop is an explicit action.
    return readPreview(() => load(key), signal);
  }
  return { id, track };
}

function PreviewProgress({ runId, id }: { runId: number; id: string }) {
  const t = useT();
  const status = useQuery({
    queryKey: ["cleanup-preview-progress", runId, id],
    queryFn: () => api.previewProgress(runId, id),
    enabled: !!id,
    refetchInterval: 500,
    gcTime: 0,
    retry: false,
  });
  const stop = useMutation({ mutationFn: () => api.stopPreview(runId, id), onError: (e) => toast(errMsg(e), "error") });
  const info = status.data;
  const labels: Record<string, string> = {
    sources: t("archive.checkSources"), outputs: t("archive.checkOutputs"), quality: t("archive.checkQuality"),
    versions: t("archive.checkVersions"), inventory: t("archive.inventory"),
    destinations: t("archive.destinations"), conflicts: t("archive.checkConflicts"),
  };
  return (
    <div className="flex items-center gap-3" data-testid="cleanup-preview-progress">
      <Progress className="flex-1" size="sm" label={(info && labels[info.phase]) || t("archive.updating")}
        done={info?.done ?? 0} total={info?.total} detail={info?.total ? `${info.done} / ${info.total}` : undefined} />
      <Button size="sm" disabled={!info || stop.isPending || stop.data?.cancelled} onClick={() => stop.mutate()}>
        {stop.data?.cancelled ? t("common.stoppingCheck") : t("common.stop")}
      </Button>
    </div>
  );
}

// Keep only the current run's choices in memory. Confirmations never survive navigation.
type CleanupDraft = {
  selectedMode: Mode; selectedCopy: boolean; includeUnverified: boolean;
  changes: Record<string, GroupChange>; archiveOnlyIds: number[]; policy: ConflictPolicy;
  filter: string; openGroups: Record<string, boolean>;
};

function CleanupForm({ scope, runId, job, lastCopyOnly, onStarted }: { scope: string; runId: number; job: CleanupJobState | null; lastCopyOnly: boolean; onStarted: (s: CleanupJobState) => void }) {
  const t = useT();
  const running = job !== null;
  const qc = useQueryClient();
  const review = useLocation().state.sharedReview;
  const shared = review?.kind === "cleanup" && review.run === runId ? review : undefined;
  const [saved] = useState(() => shared ? undefined : qc.getQueryData<CleanupDraft>(["cleanup-draft", scope]));
  const [selectedMode, setMode] = useState<Mode>(saved?.selectedMode ?? "keep");
  const [selectedCopy, setCopyOnly] = useState(saved?.selectedCopy ?? lastCopyOnly);
  const mode = job?.mode ?? selectedMode;
  const copyOnly = job ? !!job.copy_only : selectedCopy;
  const cfg = useQuery({ queryKey: ["app-config"], queryFn: api.appConfig, staleTime: 60_000 });
  const archiveAction = t(copyOnly ? "cleanup.copyOriginals" : "cleanup.moveOriginals");
  const skipArchive = t(copyOnly ? "archive.doNotCopy" : "archive.doNotMove");
  // the last mode the user ran (null = never; «delete» is never remembered): offered again when it still applies
  const [lastMode] = usePersistentState<Mode | null>("flacflow.cleanupMode", null);
  const [confirm, setConfirm] = useState("");
  const [includeUnverified, setIncludeUnverified] = useState(shared?.include_unverified ?? saved?.includeUnverified ?? false);
  const [defaulted, setDefaulted] = useState(!!saved);
  // what the user changed for this run in the archive preview (DESIGN 18.6): by group id
  const [changes, setChanges] = useState<Record<string, GroupChange>>(saved?.changes ?? {});
  const [archiveOnlyIds, setArchiveOnlyIds] = useState<number[]>(saved?.archiveOnlyIds ?? []);
  const [policy, setPolicy] = useState<ConflictPolicy>(saved?.policy ?? "keep_both");
  const [pickingGroup, setPickingGroup] = useState<ArchiveGroup | null>(null);
  const [ask, setAsk] = useState<{ mode: "delete" | "archive"; token: string } | null>(null);
  const [discardIds, setDiscardIds] = useState<number[] | null>(null);
  const [filter, setFilter] = useState(saved?.filter ?? "");
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>(saved?.openGroups ?? {});
  useEffect(() => {
    if (!defaulted || running) return;
    qc.setQueryData<CleanupDraft>(["cleanup-draft", scope], {
      selectedMode, selectedCopy, includeUnverified, changes, archiveOnlyIds, policy, filter, openGroups,
    });
  }, [qc, scope, defaulted, running, selectedMode, selectedCopy, includeUnverified, changes, archiveOnlyIds, policy, filter, openGroups]);
  // the plan must not be recomputed while the job changes the files under it
  const frozen = { staleTime: Infinity, gcTime: Infinity, refetchOnWindowFocus: false, enabled: !running } as const;
  const initialRequest = usePreviewRequest("cleanup", scope, shared?.key);
  const archiveRequest = usePreviewRequest("archive", scope);
  const preview = useQuery({
    queryKey: ["cleanup-preview", scope, includeUnverified, shared?.key],
    queryFn: ({ signal }) => initialRequest.track(signal, async key => ({
      ...await api.cleanupPreview(runId, includeUnverified, key, signal), key,
    })),
    retry: false,
    placeholderData: keepPreviousData,
    ...frozen,
    enabled: true,
  });
  const run = useQuery({ queryKey: ["export-run", runId], queryFn: () => api.exportRun(runId), staleTime: 30_000 });
  const p = preview.data;
  // the last mode is preselected when it still applies; the first time, archive when an archive folder exists (DESIGN 12.7)
  useEffect(() => {
    if (p && !defaulted) {
      setDefaulted(true);
      const ok = (m: Mode) => (m === "archive" ? p.archive.allowed : true);
      setMode(lastMode !== null && ok(lastMode) ? lastMode : p.archive.allowed ? "archive" : "keep");
    }
  }, [p, defaulted, lastMode]);
  const choiceList = useMemo<ArchiveGroupChoice[]>(() => {
    const activeGroups = new Set(p?.archive.groups.map((g) => g.id));
    for (const candidate of p?.archive.archive_only_candidates ?? []) {
      if (archiveOnlyIds.includes(candidate.album_id)) activeGroups.add(candidate.group_id);
    }
    return Object.entries(changes)
      .filter(([id, c]) => activeGroups.has(id) && Object.keys(c).length > 0)
      .map(([id, c]) => ({ id, ...c }));
  }, [p, archiveOnlyIds, changes]);
  // the plan for this run: groups by rule, destinations, conflicts and the token the run must present
  const defaults = !copyOnly && !choiceList.length && !archiveOnlyIds.length;
  const custom = mode === "archive" && !defaults && !!p?.archive.allowed;
  const archiveQ = useQuery({
    queryKey: ["cleanup-preview", scope, "archive", p?.key, includeUnverified, choiceList, archiveOnlyIds, copyOnly, custom],
    queryFn: ({ signal }) => archiveRequest.track(signal, key =>
      api.archivePreview(runId, includeUnverified, choiceList, archiveOnlyIds, copyOnly, key, p!.key, signal)),
    ...frozen,
    retry: false,
    enabled: !running && custom && !preview.isFetching && !preview.isPlaceholderData && !preview.isError,
  });
  // Keep the most recent custom plan, not an inventory for every intermediate edit.
  useEffect(() => {
    if (!archiveQ.data || !custom) return;
    qc.removeQueries({ queryKey: ["cleanup-preview", scope, "archive"], type: "inactive" });
  }, [qc, scope, archiveQ.data, custom]);
  const ap = defaults ? p?.archive : archiveQ.data;
  const allGroupsSkipped = !!ap?.groups.length && ap.groups.every((g) => g.do_not_move);
  const archiveReady = !!ap?.allowed && ap.copy_only === copyOnly && !archiveQ.isError && !archiveQ.isFetching && !preview.isError &&
    ap.groups.length > 0 && !allGroupsSkipped &&
    ap.groups.every((g) => g.do_not_move ? !g.moves.some((m) => m.archive_only) : !g.error);
  const change = (g: ArchiveGroup, c: GroupChange) => setChanges((cur) => ({ ...cur, [g.id]: { ...cur[g.id], ...c } }));
  const start = useMutation({
    mutationFn: (overwriteOk: boolean) =>
      api.cleanup(runId, mode, {
        discard_album_ids: mode === "keep" ? discardIds ?? [] : undefined,
        delete_token: mode === "delete" ? ask?.token : undefined,
        confirm_count: mode === "delete" ? Number(confirm) : undefined,
        include_unverified: includeUnverified,
        archive:
          mode === "archive" && ap
            ? {
              groups: choiceList, policy, confirm_overwrite: policy === "overwrite" && overwriteOk,
              token: ap.token, archive_only_album_ids: archiveOnlyIds, copy_only: copyOnly,
            }
            : undefined,
      }),
    onSuccess: (s) => {
      setAsk(null);
      setDiscardIds(null);
      onStarted(s);
    },
    onError: (e) => {
      setAsk(null);
      setDiscardIds(null);
      toast(errMsg(e), "error");
      setConfirm("");
      void preview.refetch();
    },
  });
  const deleteConfirmed = p !== undefined && confirm.trim() === String(p.file_count);
  const nothing =
    !p ||
    (mode === "keep"
      ? p.keep_album_count === 0
      : mode === "archive"
        ? !p.archive.allowed || !archiveReady
        : p.album_ids.length === 0);
  const busy = start.isPending || running || preview.isFetching || preview.isPlaceholderData;
  const onRun = () => {
    if (busy || nothing) return;
    if (mode === "keep" && p?.unexported_album_ids.length) setDiscardIds(p.unexported_album_ids);
    else if (mode === "delete" && p) {
      setConfirm("");
      setAsk({ mode, token: p.delete_token });
    } else if (mode === "archive" && ap && (ap.conflict_count > 0 || archiveOnlyIds.length > 0) && policy === "overwrite") setAsk({ mode, token: ap.token });
    else start.mutate(false);
  };

  const opt = (v: Mode, title: string, desc: React.ReactNode, disabled = false) => (
    <label
      className={`flex gap-3 rounded-panel border p-3 text-sm ${disabled || busy ? "cursor-not-allowed opacity-50" : "cursor-pointer"} ${
        mode === v
          ? v === "delete"
            ? "border-red-500 dark:border-red-400"
            : "border-indigo-500 bg-indigo-50 dark:border-indigo-500 dark:bg-indigo-950/40"
          : "border-zinc-200 dark:border-zinc-700 has-enabled:hover:border-(--modified)"
      }`}
    >
      <input type="radio" name="cleanup-mode" checked={mode === v} disabled={disabled || busy} onChange={() => { setIncludeUnverified(false); setMode(v); }} />
      <span className="min-w-0 wrap-anywhere">
        <span className="flex items-center gap-2 font-medium">
          {v === "delete" ? <Trash2 size={16} aria-hidden className="text-(--danger)" />
            : v === "archive" ? <Archive size={16} aria-hidden /> : <Folder size={16} aria-hidden />}
          {title}
        </span>
        <span className="text-zinc-500 dark:text-zinc-400">{desc}</span>
      </span>
    </label>
  );

  if (preview.isError && !running) return (
    <div className="space-y-2">
      <Alert tone="error">{preview.error.message}</Alert>
      <Button onClick={() => void preview.refetch()}>{t("common.retry")}</Button>
    </div>
  );
  if (!p) return <PreviewProgress key={initialRequest.id} runId={runId} id={initialRequest.id} />;

  // the albums the chosen mode takes, from the preview
  const archive = ap ?? p.archive;
  const unverified = mode === "archive" ? p.archive.unverified : p.unverified;
  const canReviewArchive = p.archive.allowed || (p.archive.configured && p.archive.unverified.length > 0);
  const candidates = p.archive.archive_only_candidates ?? [];
  const modeIds = new Set(mode === "keep" ? p.keep_album_ids : mode === "archive" ? archive.album_ids : p.album_ids);
  const unexported = new Set(p.unexported_album_ids);
  const rows = [...p.albums, ...(mode === "archive" ? candidates : [])].filter((a) => modeIds.has(a.album_id));
  const blockedIds = new Map(p.blocked.filter(b => mode !== "archive" || b.kind !== "output_unavailable").map((b) => [b.album_id, b]));
  const warnings = p.blocked.filter(b => b.kind === "output_unavailable");
  const metadataWarnings = warnings.filter(b => metadataCodes.has(msgCode(b.reason)));
  const otherWarnings = warnings.filter(b => !metadataCodes.has(msgCode(b.reason)) &&
    (mode !== "archive" || ["cleanup.quality", "cleanup.skipped_metadata"].includes(msgCode(b.reason))));
  const unverifiedIds = new Set(unverified.map((u) => u.album_id));
  const q = filter.trim().toLowerCase();
  const match = (...s: string[]) => !q || s.some((x) => x.toLowerCase().includes(q));
  const shown = rows.filter((a) => match(a.name, a.folder));
  const statusOf = (id: number): CleanupAlbumStatus | "waiting" => (job ? (job.album_status[String(id)] ?? "waiting") : "waiting");
  const afterRun = (id: number): CleanupAlbumStatus | null => (job ? (job.album_status[String(id)] ?? null) : null);
  const groups = ap?.groups ?? [];
  const movesCount = groups.reduce((n, g) => n + g.moves.length, 0);
  const many = rows.length > MANY || movesCount > MANY;
  const groupOpen = (g: ArchiveGroup) => openGroups[g.id] ?? (groups.length === 1 && !many);
  const archivingGroups = groups.filter((g) => !g.do_not_move && !g.error && g.moves.length > 0);
  const destinations = new Set(archivingGroups.map((g) => g.destination)).size;
  const skippedGroups = groups.filter((g) => g.do_not_move);
  const skippedAlbums = skippedGroups.flatMap((g) => g.albums).join(", ");
  const skippedPaths = skippedGroups.flatMap((g) => g.moves.map((m) => m.from));
  const extras = archive.extra_files.filter((file) => !skippedPaths.some((path) => file === path || file.startsWith(path + "/")));
  const missingCopies = p.uncopied_count > 0 && (
    <p className="font-medium text-(--warning)">
      {t("cleanup.uncopied", { n: p.uncopied_count })}
      {p.archive.configured && ` ${t("cleanup.archiveInstead")}`}
    </p>
  );
  const groupBusy = busy || archiveQ.isFetching;
  const pending = !running && (preview.isFetching || preview.isPlaceholderData || archiveQ.isFetching);
  const files = mode === "keep" ? rows.reduce((n, a) => n + a.files, 0) : mode === "archive" ? archive.file_count : p.file_count;
  const albumsN = mode === "keep" ? p.keep_album_count : mode === "archive" ? archive.album_ids.length : p.album_ids.length;
  const exclusions = [
    ...(includeUnverified ? [] : unverified),
    ...(mode === "delete" ? p.forced_albums : []),
    ...p.blocked.filter((b) => b.kind !== "output_unavailable"),
  ].filter((b) => !modeIds.has(b.album_id));
  const notEligible = [...new Map(exclusions.map((b) => [b.album_id, b])).values()];
  const zipReason = mode === "delete" ? p.zip?.reason : mode === "archive" ? archive.zip?.reason : null;
  const filterBox = (n: number) =>
    n > MANY && (
      <input
        className="input w-full max-w-xs"
        placeholder={t("cleanup.filter")}
        aria-label={t("cleanup.filter")}
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        data-testid="cleanup-filter"
      />
    );
  const th = "px-2 py-1 text-left text-xs font-semibold text-zinc-500 dark:text-zinc-400";

  return (
    <div className="space-y-4" data-testid="cleanup-page">
      {!running && <div className="flex justify-end">
        <Button size="sm" icon={RefreshCw} disabled={groupBusy} data-testid="cleanup-recheck" onClick={() => {
          qc.removeQueries({ queryKey: ["cleanup-preview", scope], type: "inactive" });
          void preview.refetch();
        }}>{t("cleanup.recheck")}</Button>
      </div>}
      {preview.isFetching && !running && <PreviewProgress key={initialRequest.id} runId={runId} id={initialRequest.id} />}
      {p.zip && (
        <div className="rounded-control border border-sky-300 bg-sky-50 p-2 text-xs dark:border-sky-800 dark:bg-sky-950/40" data-testid="cleanup-zip">
          <div className="font-medium">
            <Archive size={13} aria-hidden className="mr-1 inline" />{" "}
            {t.rich("export.sourceIsZip", { path: <span className="break-all font-mono">{p.zip.rel}</span>, size: fmtSize(p.zip.size) })}
          </div>
          <p className="mt-1">
            {t.rich("export.zipExplain", {
              archive: LABEL.archive,
              delete: LABEL.delete,
              zip: <strong>{t("common.zip")}</strong>,
              files: t("export.filesInsideN", { n: p.zip.inner_files }),
              albums: p.zip.albums,
            })}
          </p>
          {zipReason && <p className="mt-1 font-medium text-(--warning)" data-testid="cleanup-zip-reason">{t.msg(zipReason)}</p>}
        </div>
      )}
      {mode === "archive" && unverified.length > 0 && (
        <div className="rounded-control border border-sky-300 bg-sky-50 p-2 text-xs dark:border-sky-800 dark:bg-sky-950/40" data-testid="cleanup-unverified">
          <ul className="space-y-0.5">
            {unverified.map((u) => (
              <li key={u.album_id} className="flex items-start gap-1">
                <Info size={13} aria-hidden className="mt-0.5 shrink-0" /> {t("export.skippedAtDestination", { name: u.name })}
              </li>
            ))}
          </ul>
          <label className="mt-1 flex items-center gap-2">
            <input type="checkbox" checked={includeUnverified} disabled={busy} onChange={(e) => setIncludeUnverified(e.target.checked)} />
            {t("export.includeTheseAlbums")}
          </label>
        </div>
      )}
      {p.errors.map((e, i) => (
        <p key={i} className="text-sm text-red-700 dark:text-red-400">
          {t.msg(e)}
        </p>
      ))}
      {candidates.length === 0 && run.data && run.data.status === "done" && run.data.totals.error === 0 && run.data.totals.verify_failed === 0 && (run.data.forced?.length ?? 0) === 0 && <AutoModeSuggestion run={run.data as ExportRun} />}

      <Section title={t("cleanup.sources")} subtitle={mode === "keep" ? t("export.keepAlbumsMessage", { n: p.keep_album_count }) : undefined} testId="cleanup-step-mode">
        {p.mixed && <p className="text-sm">{t("be.workspace.mixed_keep")}</p>}
        {p.cue && <p className="text-sm" data-testid="cleanup-cue">{t("be.cue.keep_only")}</p>}
        <div className="grid gap-2 md:grid-cols-3" role="radiogroup">
          {opt("keep", LABEL.keep, t("export.theAlbumsAre"))}
          {!p.cue && opt(
            "archive",
            LABEL.archive,
            p.archive.configured ? (
              <>
                {!p.archive.allowed && canReviewArchive && <strong className="block">{t("cleanup.reviewUnverified")}</strong>}
                {t(p.zip ? "export.archiveDescZip" : "export.archiveDescFolders")}{" "}
                <Link to="/settings" search={{ tab: "cleanup", section: "archive" }} className="link inline-flex items-center gap-0.5" data-testid="cleanup-archive-rules-link">
                  <Settings size={12} aria-hidden /> {t("settingsSec.archiveRulesLink")}
                </Link>
                {p.archive.error && <span className="block text-red-700 dark:text-red-400">{t.msg(p.archive.error)}</span>}
                {!canReviewArchive && !p.archive.error && <span className="block">{t("export.notAvailableNo")}</span>}
              </>
            ) : (
              <>
                {t("export.notAvailableReason", { reason: p.archive.roots_configured ? t("export.noArchiveFolder") : t("export.noArchiveRoot") })}{" "}
                {!p.archive.roots_configured && <>{t(cfg.data?.local ? "local.archive" : "export.noArchiveRootHow")} </>}
                <Link to="/settings" search={{ tab: "cleanup", section: "archive" }} className="link" data-testid="cleanup-archive-settings">
                  {t("export.settingsArchive")}
                </Link>
              </>
            ),
            !canReviewArchive,
          )}
          {!p.cue && opt(
            "delete",
            LABEL.delete,
            p.delete_allowed
              ? (p.zip ? t("export.permanentlyDeletesThe") : t("export.permanentlyDeletesTheSourceFiles"))
              : p.zip?.reason ? t.msg(p.zip.reason) : t("export.notAvailableNoAlbumCan"),
            !p.delete_allowed,
          )}
        </div>
        {metadataWarnings.length > 0 && (
          <div className="rounded-control border border-amber-400 p-2 text-sm" data-testid="cleanup-delete-blocked">
            <p role="status"><strong>{t("cleanup.deleteBlockedLabel")} · {t("count.album", { n: metadataWarnings.length })}</strong> {t("cleanup.metadataSummary")}</p>
            {(mode !== "keep" || metadataWarnings.some(b => !modeIds.has(b.album_id))) && (
              <details className="mt-1">
                <summary className="cursor-pointer">{t("cleanup.affectedAlbums")}</summary>
                {metadataWarnings.map(b => <div key={b.album_id} className="mt-2"><strong>{b.name}</strong><BlockDetails block={b} /></div>)}
              </details>
            )}
          </div>
        )}
        {otherWarnings.map(b => (
          <div key={b.album_id} role="status" className="break-words rounded-control border border-amber-400 p-2 text-sm" data-testid="cleanup-delete-blocked">
            <strong>{b.name}</strong>
            <BlockDetails block={b} />
          </div>
        ))}
        {mode === "archive" && (
          <fieldset className="space-y-2" disabled={busy}>
            <legend className="text-sm font-medium">{t("cleanup.archiveAction")}</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
              <label className="flex items-center gap-2">
                <input type="radio" name="archive-action" checked={!copyOnly} onChange={() => setCopyOnly(false)} />
                {t("cleanup.moveOriginals")}
              </label>
              <label className="flex items-center gap-2">
                <input type="radio" name="archive-action" checked={copyOnly} onChange={() => setCopyOnly(true)} aria-describedby="archive-copy-hint" />
                {t("cleanup.copyOriginals")}
              </label>
            </div>
            <p id="archive-copy-hint" className="text-xs text-zinc-500 dark:text-zinc-400">{t("cleanup.copyHint")}</p>
          </fieldset>
        )}
        {p.forced_albums.length > 0 && (
          <div className="rounded-control border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-forced">
            <div className="font-medium">{t("export.albumsWithForced")}</div>
            <ul className="list-disc pl-4">
              {p.forced_albums.map((f) => (
                <li key={f.album_id}>{f.name}</li>
              ))}
            </ul>
          </div>
        )}
      </Section>

      <Section
        title={t("cleanup.albums")}
        subtitle={
          mode === "archive"
            ? skippedAlbums ? t("cleanup.skipAlbums", { albums: skippedAlbums })
              : t(copyOnly ? "export.copyAlbumsMessage" : "export.archiveAlbumsMessage", { albums: t("count.album", { n: archive.album_ids.length }), tracks: t("count.track", { n: archive.track_count }) })
            : mode === "delete"
              ? t("export.deleteAlbumsMessage", { albums: t("count.album", { n: p.album_ids.length }), tracks: t("count.track", { n: p.track_count }) })
              : undefined
        }
        actions={filterBox(rows.length)}
        testId="cleanup-step-albums"
      >
        <div className="overflow-x-auto" role="region" aria-label={t("cleanup.albums")} tabIndex={0}>
          <table role="table" className="ff-cleanup-table w-full sm:table-fixed text-sm [overflow-wrap:anywhere]" data-testid="cleanup-albums">
            <thead className="max-sm:sr-only">
              <tr className="border-b border-zinc-200 dark:border-zinc-700">
                <th className={th}>{t("cleanup.colAlbum")}</th>
                <th className={th}>{t("cleanup.colFolder")}</th>
                <th className={`${th} w-20 whitespace-nowrap text-right`}>{t("cleanup.colFiles")}</th>
                <th className={th}>{t("cleanup.colStatus")}</th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {shown.map((a) => (
                <tr role="row" key={a.album_id} className="border-b border-zinc-100 align-top dark:border-zinc-800" data-testid="cleanup-album-row">
                  <td role="cell" className="px-2 py-1">{a.name || "—"}</td>
                  <td role="cell" className="max-w-xs px-2 py-1"><MobileColumn label={t("cleanup.colFolder")} />
                    <span className="block sm:truncate font-mono text-xs" title={a.folder}>{a.folder || "."}</span>
                  </td>
                  <td role="cell" className="whitespace-nowrap px-2 py-1 text-right tabular-nums"><MobileColumn label={t("cleanup.colFiles")} />{a.files}</td>
                  <td role="cell" className="px-2 py-1 text-xs"><MobileColumn label={t("cleanup.colStatus")} />
                    {job ? (
                      <StatusIcon status={statusOf(a.album_id)} copyOnly={copyOnly} />
                    ) : mode === "archive" && archiveOnlyIds.includes(a.album_id) ? (
                      <span>{t("cleanup.archiveOnly")}</span>
                    ) : mode === "keep" && unexported.has(a.album_id) ? (
                      <span className="text-(--warning)">{t("cleanup.unexported")}</span>
                    ) : blockedIds.get(a.album_id)?.kind === "output_unavailable" ? (
                      <BlockStatus block={blockedIds.get(a.album_id)!} />
                    ) : blockedIds.has(a.album_id) ? (
                      <span className="text-(--warning)">{t("cleanup.statusChanged")}</span>
                    ) : unverifiedIds.has(a.album_id) ? (
                      <span>{t("cleanup.statusUnverified")}</span>
                    ) : (
                      <span className="text-green-700 dark:text-green-400">{t("cleanup.statusReady")}</span>
                    )}
                  </td>
                </tr>
              ))}
              {shown.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-2 py-3 text-center text-xs text-zinc-500 dark:text-zinc-400">{t("cleanup.noMatch")}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {notEligible.length > 0 && (
          <details className="rounded-control border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-blocked" open={mode === "delete" ? true : undefined}>
            <summary className="cursor-pointer font-medium">{t("cleanup.notEligible", { n: notEligible.length })}</summary>
            <ul className="mt-1 list-disc pl-4">
              {notEligible.map((b) => (
                <li key={b.album_id} className="break-words">
                  {b.name}: {t.msg(b.reason)}
                </li>
              ))}
            </ul>
          </details>
        )}
      </Section>

      {mode === "archive" && p.archive.allowed && candidates.length > 0 && (
        <Section title={t("cleanup.archiveOnlyTitle")} subtitle={t("cleanup.archiveOnlyDescription")} testId="cleanup-archive-only">
          <ul className="space-y-2">
            {candidates.map((a) => {
              const stays = choiceList.some((g) => g.id === a.group_id && g.do_not_move);
              return (
                <li key={a.album_id}>
                  <label className="flex items-start gap-2 rounded-control border border-zinc-200 p-2 text-sm dark:border-zinc-700">
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={archiveOnlyIds.includes(a.album_id)}
                      disabled={busy || stays}
                      aria-label={t("cleanup.archiveOnlyChoice", { folder: a.folder })}
                      onChange={(e) => {
                        const checked = e.target.checked;
                        setArchiveOnlyIds((ids) => checked ? [...ids, a.album_id].sort((a, b) => a - b) : ids.filter((id) => id !== a.album_id));
                      }}
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium">{a.name}</span>
                      <span className="block break-all font-mono text-xs text-zinc-500 dark:text-zinc-400">{a.folder}</span>
                      <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t("count.file", { n: a.files })}</span>
                      {stays && <span className="block text-xs text-zinc-500 dark:text-zinc-400">{skipArchive}</span>}
                    </span>
                    <span>{t("cleanup.archiveOnly")}</span>
                  </label>
                </li>
              );
            })}
          </ul>
        </Section>
      )}

      {mode === "archive" && p.archive.allowed && (
        <Section title={t("cleanup.archiveSection")} testId="cleanup-detail">
          {archiveQ.isFetching && !running && <PreviewProgress key={archiveRequest.id} runId={runId} id={archiveRequest.id} />}
          {archiveQ.error && (
            <div className="space-y-2">
              <p className="text-sm text-red-700 dark:text-red-400">{archiveQ.error.message}</p>
              <Button size="sm" onClick={() => void archiveQ.refetch()}>{t("common.retry")}</Button>
              {archiveOnlyIds.length > 0 && (
                <Button size="sm" onClick={() => setArchiveOnlyIds([])}>{t("cleanup.clearArchiveOnly")}</Button>
              )}
            </div>
          )}
          {filterBox(movesCount)}
          <ul className="space-y-2" data-testid="archive-groups">
            {groups.map((g) => (
              <ArchiveGroupCard
                key={g.id}
                g={g}
                open={groupOpen(g)}
                busy={groupBusy}
                skipLabel={groups.length > 1 || g.do_not_move ? skipArchive : undefined}
                canSkip={g.do_not_move || !g.moves.some((m) => m.archive_only) && archivingGroups.some((other) => other.id !== g.id)}
                filter={q}
                onToggle={() => setOpenGroups((cur) => ({ ...cur, [g.id]: !groupOpen(g) }))}
                onChange={(c) => change(g, c)}
                onPick={() => setPickingGroup(g)}
                onReset={() => setChanges((cur) => ({ ...cur, [g.id]: { ...cur[g.id], destination: null } }))}
                afterRun={job ? afterRun : null}
              />
            ))}
          </ul>
          {allGroupsSkipped && !groupBusy && <Alert tone="warn">{t("archive.oneGroupRequired")}</Alert>}
          {ap && ap.conflict_count > 0 && (
            <div className="space-y-1 rounded-control border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="archive-conflicts">
              <div className="font-medium">{t("archive.conflictsTitle", { n: ap.conflict_count })}</div>
              <details>
                <summary className="cursor-pointer">{t("cleanup.showConflicts")}</summary>
                <ul className="mt-1 space-y-0.5">
                  {ap.conflicts.map((c) => (
                    <li key={c.to} className="min-w-0">
                      <span className="break-all font-mono" title={c.from}>{c.from}</span>
                      <span aria-hidden className="mx-1">→</span>
                      <span className="break-all font-mono">{c.to}</span>
                      {c.kind === "type" && <span className="ml-1">({t("archive.conflictType")})</span>}
                    </li>
                  ))}
                </ul>
                {ap.conflict_count > ap.conflicts.length && <div>{t("archive.moreConflicts", { n: ap.conflict_count - ap.conflicts.length })}</div>}
              </details>
              <p>{t("archive.conflictsHelp")}</p>
              <div className="space-y-1" role="radiogroup">
                {(["keep_both", "skip", "overwrite"] as const).map((v) => (
                  <label key={v} className="flex items-start gap-2">
                    <input type="radio" name="archive-policy" className="mt-0.5" checked={policy === v} disabled={busy} onChange={() => setPolicy(v)} data-testid={`archive-policy-${v}`} />
                    <span>{v === "keep_both" ? t("archive.policyKeepBoth") : v === "skip" ? t(copyOnly ? "archive.policySkipCopy" : "archive.policySkip") : t("archive.policyOverwrite")}</span>
                  </label>
                ))}
              </div>
            </div>
          )}
          <div className="space-y-1 rounded-control bg-zinc-100 p-2 text-xs dark:bg-zinc-800">
            {archive.left.length > 0 && (
              <div className="text-(--warning)">
                {t.rich("export.leftUnexported", { n: archive.left.length, list: <span className="font-mono">{archive.left.join(", ")}</span> })}
              </div>
            )}
            {extras.length > 0 && (
              <div className="wrap-anywhere" data-testid="cleanup-extra">
                {t.rich("export.extraArchived", { list: <span className="font-mono">{extras.join(", ")}</span> })}
                {!skippedAlbums && archive.extra_files_more > 0 && ` +${archive.extra_files_more}`}
              </div>
            )}
            {!pending && ap && <div>{t.rich("export.filesInvolvedArchive", { n: <strong>{ap.file_count}</strong> })}</div>}
          </div>
        </Section>
      )}

      {mode === "delete" && (
        <Section title={t("cleanup.deleteSection")} testId="cleanup-detail">
          <div className="rounded-control bg-zinc-100 p-2 text-xs dark:bg-zinc-800">
            {p.whole_folders.length > 0 && (
              <div>{t.rich("export.wholeFolders", { n: p.whole_folders.length, list: <span className="font-mono">{p.whole_folders.join(", ")}</span> })}</div>
            )}
            {p.files.length > 0 && <div>{t("export.singleFiles", { n: p.files.length })}</div>}
            {p.left.length > 0 && (
              <div className="text-(--warning)">
                {t.rich("export.leftUnexported", { n: p.left.length, list: <span className="font-mono">{p.left.join(", ")}</span> })}
              </div>
            )}
            {missingCopies}
            {p.uncopied_count > 0 && (
              <div className="font-mono wrap-anywhere text-(--warning)" data-testid="cleanup-uncopied">
                {p.uncopied_extras.join(", ")}
                {p.uncopied_count > p.uncopied_extras.length && ` +${p.uncopied_count - p.uncopied_extras.length}`}
              </div>
            )}
            {p.extra_files.length > 0 && p.uncopied_count < p.extra_files.length + p.extra_files_more && (
              <div data-testid="cleanup-extra">
                {t.rich("export.extraDeleted", { list: <span className="font-mono">{p.extra_files.join(", ")}</span> })}
                {p.extra_files_more > 0 && ` +${p.extra_files_more}`}
              </div>
            )}
            <div>
              {t("export.filesInvolved")} <strong>{p.file_count}</strong>
            </div>
          </div>
        </Section>
      )}

      <div className="card sticky bottom-[calc(0.5rem+var(--player-h,0px))] z-10 space-y-2 p-3" style={{ background: "var(--surface)" }} data-testid="cleanup-footer">
        {job ? (
          <CleanupProgress job={job} />
        ) : (
          <>
            <p className="text-sm" data-testid="cleanup-summary">
              {pending || archiveQ.isError ? (
                <>{mode === "archive" && archiveAction} {pending && t("archive.updating")}</>
              ) : <Summary archiveAction={mode === "archive" ? archiveAction : null} mixed={!!skippedAlbums} albums={albumsN} files={files} destinations={destinations} conflicts={ap?.conflict_count ?? 0} policy={policy} />}
            </p>
            {mode === "keep" && unexported.size > 0 && (
              <Alert tone="warn" data-testid="cleanup-discard-warning">
                {t("cleanup.discardWarning", { n: unexported.size })}
              </Alert>
            )}
            <div className="flex flex-wrap items-center justify-end gap-2">
              <Link to="/export" className="btn" data-testid="cleanup-back">
                <ArrowLeft size={14} aria-hidden /> {t(mode === "keep" && unexported.size ? "cleanup.exportAgain" : "cleanup.backToExport")}
              </Link>
              <Button variant={mode === "delete" ? "danger" : "primary"} disabled={nothing || busy} onClick={(e) => { e.currentTarget.focus({ preventScroll: true }); onRun(); }} data-testid="cleanup-run">
                {mode === "archive" ? archiveAction : LABEL[mode]}
              </Button>
            </div>
          </>
        )}
      </div>

      <ConfirmDialog
        open={discardIds !== null}
        title={t("cleanup.discardTitle")}
        message={t("cleanup.discardWarning", { n: discardIds?.length ?? 0 })}
        confirmLabel={t("cleanup.discardConfirm")}
        danger
        busy={start.isPending}
        onConfirm={() => start.mutate(false)}
        onCancel={() => setDiscardIds(null)}
      />
      <Dialog
        open={ask?.mode === "delete"}
        onClose={() => setAsk(null)}
        title={t("cleanup.confirmDeleteTitle")}
        size="sm"
        busy={start.isPending}
        destructive
        testId="cleanup-delete-confirm"
        footer={
          <>
            <Button onClick={() => setAsk(null)} disabled={start.isPending}>{t("common.cancel")}</Button>
            <Button variant="danger" disabled={!deleteConfirmed || busy || ask?.token !== p.delete_token} onClick={() => start.mutate(false)} data-testid="cleanup-delete-go">
              {LABEL.delete}
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-sm">
          {missingCopies}
          <p>{t("export.deleteAlbumsMessage", { albums: t("count.album", { n: p.album_ids.length }), tracks: t("count.track", { n: p.track_count }) })}</p>
          <label className="block">
            {t.rich("export.confirmTypeNumber", { n: <strong>{p.file_count}</strong> })}
            <input
              className="input mt-1 block w-32 !border-red-300 dark:!border-red-800"
              inputMode="numeric"
              value={confirm}
              aria-label={t("export.numberOfFiles")}
              data-testid="cleanup-confirm-count"
              onChange={(e) => setConfirm(e.target.value)}
            />
          </label>
        </div>
      </Dialog>
      <ConfirmDialog
        open={ask?.mode === "archive"}
        title={t("cleanup.confirmOverwriteTitle")}
        message={t(copyOnly ? "archive.confirmOverwriteCopy" : "archive.confirmOverwrite")}
        confirmLabel={archiveAction}
        danger
        busy={start.isPending}
        onConfirm={() => {
          if (ask?.mode === "archive" && ask.token === ap?.token && archiveReady && !busy) start.mutate(true);
          else setAsk(null);
        }}
        onCancel={() => setAsk(null)}
      />
      <ExportFolderPicker
        open={pickingGroup !== null}
        kind="archive"
        initial={pickingGroup?.destination ?? ""}
        title={t("archive.destination")}
        onCancel={() => setPickingGroup(null)}
        onPick={(path) => {
          if (pickingGroup) change(pickingGroup, { destination: path });
          setPickingGroup(null);
        }}
      />
    </div>
  );
}

function Summary({ archiveAction, mixed, albums, files, destinations, conflicts, policy }: { archiveAction: string | null; mixed: boolean; albums: number; files: number; destinations: number; conflicts: number; policy: ConflictPolicy }) {
  const t = useT();
  const base = t("cleanup.summaryBase", { albums: t("count.album", { n: albums }), files: t("count.file", { n: files }) });
  if (!archiveAction) return <>{base}</>;
  return (
    <>
      {archiveAction} · {mixed ? t("cleanup.mixedGroups") : base} → {t("cleanup.summaryDest", { n: destinations })}
      {conflicts > 0 && ` · ${t("cleanup.summaryConflicts", { n: conflicts })}, ${t("cleanup.summaryPolicy", { policy: t.dyn("cleanup.policy", policy) })}`}
    </>
  );
}

/** Progress of the cleanup job, in place of the run button: albums bar, current album, files, phase. */
function CleanupProgress({ job }: { job: CleanupJobState }) {
  const t = useT();
  const cancel = useMutation({ mutationFn: api.stopCleanupVerification });
  return (
    <div className="space-y-1" data-testid="cleanup-progress" data-phase={job.phase}>
      {job.albums_total > 0 && <Progress done={job.albums_done} total={job.albums_total} />}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
        <span className="inline-flex items-center gap-1 font-medium"><Spinner size={12} /> {t.dyn("cleanup.phase", job.phase)}</span>
        {job.albums_total > 0 && <span>{t("cleanup.albumsOf", { done: job.albums_done, total: job.albums_total })}</span>}
        {job.files_total > 0 && <span>{t("cleanup.filesOf", { done: job.files_done, total: job.files_total })}</span>}
        {job.current && <span className="min-w-0 truncate text-zinc-600 dark:text-zinc-400" data-testid="cleanup-current">{job.current}</span>}
      </div>
      {job.phase === "verifying" && job.run_id !== null ? (
        <Button disabled={cancel.isPending} onClick={() => cancel.mutate(job.run_id!)}>{t("common.stop")}</Button>
      ) : (
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("cleanup.runningHint")}</p>
      )}
      {cancel.isError && <p role="alert">{cancel.error.message}</p>}
    </div>
  );
}

/** One group of the archive preview: the albums an archive rule (or the default) applies to, where they go in this run
 * (editable), how much of their path is kept, and a table with each album's source and destination. */
function ArchiveGroupCard({
  g,
  open,
  busy,
  skipLabel,
  canSkip,
  filter,
  afterRun,
  onToggle,
  onChange,
  onPick,
  onReset,
}: {
  g: ArchiveGroup;
  open: boolean;
  busy: boolean;
  skipLabel?: string;
  canSkip: boolean;
  filter: string;
  afterRun: ((id: number) => CleanupAlbumStatus | null) | null;
  onToggle: () => void;
  onChange: (c: GroupChange) => void;
  onPick: () => void;
  onReset: () => void;
}) {
  const t = useT();
  const groupName = g.rule ? t("archive.ruleGroup", { source: g.rule.source }) : t("archive.defaultGroup");
  const edited = g.destination !== g.default_destination;
  const samples = g.moves.filter((m) => m.kind !== "file");
  const sample = (samples.find((m) => m.from.split("/").length >= 3) ?? samples[0])?.from;
  const moves = g.moves.filter((m) => !filter || [...(m.albums ?? []), m.from, m.to ?? ""].some((x) => x.toLowerCase().includes(filter)));
  const w = g.warning;
  const th = "px-2 py-1 text-left text-xs font-semibold text-zinc-500 dark:text-zinc-400";
  void afterRun;
  return (
    <li className="space-y-2 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="archive-group" data-group-id={g.id}>
      <div className="flex flex-wrap items-center gap-2">
        <button className="flex items-center gap-1 text-sm font-medium" aria-expanded={open} aria-label={`${groupName} · ${t("cleanup.toggleGroup")}`} onClick={onToggle} data-testid="archive-group-toggle">
          {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
          {groupName}
        </button>
        <span className="text-zinc-500 dark:text-zinc-400" data-testid="archive-group-counts">
          {t("count.album", { n: g.moves.length })} · {t("count.file", { n: g.file_count ?? 0 })}
        </span>
        {skipLabel && (
          <label className="ml-auto flex items-center gap-2">
            <input type="checkbox" checked={g.do_not_move} disabled={busy || !canSkip} onChange={(e) => onChange({ do_not_move: e.target.checked })} data-testid="archive-do-not-move" />
            <span>{skipLabel}</span>
          </label>
        )}
      </div>
      {g.do_not_move ? (
        <p className="text-zinc-500 dark:text-zinc-400">{t("archive.doNotMoveNote")}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{t("archive.destination")}</span>
            <span className="min-w-0 flex-1 break-all font-mono" data-testid="archive-group-destination">{g.destination || "—"}</span>
            <Button size="sm" icon={Folder} onClick={onPick} disabled={busy} data-testid="archive-group-pick">
              {t("common.browse")}
            </Button>
            {edited && g.rule && (
              <Button size="sm" onClick={onReset} disabled={busy}>
                {t("archive.resetDestination")}
              </Button>
            )}
          </div>
          <div className="flex flex-wrap items-start gap-2">
            <span className="pt-1 font-medium">{t("archive.keepFrom")}</span>
            <KeepFromSelect
              value={g.keep_from}
              onChange={(v: ArchiveKeepFrom) => onChange({ keep_from: v })}
              ruleSource={g.rule?.source ?? ""}
              destination={g.destination}
              sample={sample}
              testId="archive-keep-from"
              exampleTestId="archive-example"
              label={t("archive.keepFrom")}
              disabled={busy}
            />
          </div>
          {w && !g.error && (
            <div className="flex flex-wrap items-center gap-2 rounded-control border border-amber-300 bg-amber-50 p-2 dark:border-amber-800 dark:bg-amber-950/40" data-testid="archive-duplicate-segment">
              <AlertTriangle size={14} aria-hidden className="shrink-0 text-(--warning)" />
              <span className="min-w-0 flex-1">{t("archive.duplicateSegment", { segment: w.destination_segment })}</span>
              {g.rule && g.keep_from !== "rule_folder" && (
                <Button size="sm" disabled={busy} onClick={() => onChange({ keep_from: "rule_folder" })} data-testid="archive-use-rule-folder">
                  {t("archive.useRuleFolder")}
                </Button>
              )}
            </div>
          )}
          {g.error && <p className="text-red-700 dark:text-red-400" data-testid="archive-group-error">{t("archive.groupError", { error: t.msg(g.error) })}</p>}
        </>
      )}
      {open && !g.do_not_move && !g.error && (
        <div className="overflow-x-auto" role="region" aria-label={groupName} tabIndex={0}>
          <table role="table" className="ff-cleanup-table w-full [overflow-wrap:anywhere]" data-testid="archive-group-table">
            <thead className="max-sm:sr-only">
              <tr className="border-b border-zinc-200 dark:border-zinc-700">
                <th className={th}>{t("cleanup.colAlbum")}</th>
                <th className={th}>{t("cleanup.colFrom")}</th>
                <th className={th}>{t("cleanup.colTo")}</th>
                <th className={`${th} whitespace-nowrap text-right`}>{t("cleanup.colFiles")}</th>
                <th className={`${th} whitespace-nowrap text-right`}>{t("cleanup.colConflicts")}</th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {moves.map((m) => (
                <tr role="row" key={m.from} className="border-b border-zinc-100 align-top dark:border-zinc-800" data-testid="archive-album-row">
                  <td role="cell" className="px-2 py-1">
                    {(m.albums ?? []).join(", ") || "—"}
                    {m.archive_only && <span className="block text-zinc-500 dark:text-zinc-400">{t("cleanup.archiveOnly")}</span>}
                  </td>
                  <td role="cell" className="max-w-[16rem] px-2 py-1"><MobileColumn label={t("cleanup.colFrom")} /><span className="block sm:truncate font-mono" title={m.from} data-testid="archive-row-from">{m.from}</span></td>
                  <td role="cell" className="px-2 py-1"><MobileColumn label={t("cleanup.colTo")} /><span className="break-all font-mono text-indigo-700 dark:text-indigo-300" data-testid="archive-row-to">{m.to ?? "—"}</span></td>
                  <td role="cell" className="whitespace-nowrap px-2 py-1 text-right tabular-nums"><MobileColumn label={t("cleanup.colFiles")} />{m.files ?? 0}</td>
                  <td role="cell" className={`whitespace-nowrap px-2 py-1 text-right tabular-nums ${(m.conflicts ?? 0) > 0 ? "font-medium text-red-700 dark:text-red-400" : ""}`}><MobileColumn label={t("cleanup.colConflicts")} />{m.conflicts ?? 0}</td>
                </tr>
              ))}
              {moves.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-2 py-3 text-center text-zinc-500 dark:text-zinc-400">{t("cleanup.noMatch")}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </li>
  );
}

export type { CleanupPreview };

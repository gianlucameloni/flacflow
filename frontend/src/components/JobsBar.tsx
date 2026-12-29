import { useReviews, reviewLabels } from "../api/reviews";
import { useIsFetching, useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CircleStop } from "lucide-react";
import { type ReactNode, useState } from "react";
import { api } from "../api/client";
import { playerCopyRunning } from "../api/types";
import { fmtSize } from "../lib";
import { useAnalysisState } from "../hooks/useAnalysis";
import { useIntegrityState } from "../hooks/useIntegrity";
import { BULK_FILL_REVIEW_HASH, useBulkFillState } from "../hooks/useBulkFill";
import { useLyricsState } from "../hooks/useLyrics";
import { ConfirmDialog } from "./ConfirmDialog";
import { Button } from "./ui/Button";
import { Progress } from "./ui/Progress";
import { Spinner } from "./ui/Spinner";
import { labelMap, translate, useT } from "../i18n";

export const stopExportMessage = () => translate("common.stopExportMessage");

export function fmtEta(s: number | null | undefined): string {
  if (s == null) return "";
  return s < 60 ? `~${s} s` : `~${Math.round(s / 60)} min`;
}

/** Stage ids sent by the backend (Italian words) -> label. */
const AUTO_STAGES = labelMap("autoStage");

interface Job {
  key: string;
  label: string;
  done: number;
  total: number;
  eta?: string;
  current?: string;
  /** replaces the default "done/total" text (e.g. sizes) */
  detail?: string;
  onStop?: () => void;
  stopping?: boolean;
  stopLabel?: string;
  link?: ReactNode;
}

/** Running long jobs (integrity, analysis, destination check, export, verifica cartella, applica struttura, compare) of every page. */
export function useRunningJobs(): { jobs: Job[]; confirmStop: ReactNode } {
  const t = useT();
  const qc = useQueryClient();
  const integrity = useIntegrityState();
  const analysis = useAnalysisState();
  const lyrics = useLyricsState();
  const bulkFill = useBulkFillState();
  const runs = useQuery({
    queryKey: ["export-runs"],
    queryFn: api.exportRuns,
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "running") ? 3000 : false),
  });
  const runningRun = runs.data?.find((r) => r.status === "running");
  const run = useQuery({
    queryKey: ["export-run", runningRun?.id],
    queryFn: () => api.exportRun(runningRun!.id),
    enabled: !!runningRun,
    refetchInterval: 2000,
  });
  const compare = useQuery({
    queryKey: ["compare-session"],
    queryFn: api.compareState,
    refetchInterval: (q) => (q.state.data?.status === "running" ? 1500 : false),
  });
  const folderCheck = useQuery({
    queryKey: ["folder-check"],
    queryFn: api.folderCheckState,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const stopFolderCheck = useMutation({ mutationFn: api.folderCheckCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["folder-check"] }) });
  const restructure = useQuery({
    queryKey: ["restructure"],
    queryFn: api.restructureState,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const stopRestructure = useMutation({ mutationFn: api.restructureCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["restructure"] }) });
  const playerCopy = useQuery({
    queryKey: ["player-copy"],
    queryFn: api.playerCopyState,
    refetchInterval: (q) => playerCopyRunning(q.state.data) ? 1500 : false,
  });
  const stopPlayerCopy = useMutation({ mutationFn: api.playerCopyCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["player-copy"] }) });
  const wsStatus = useQuery({ queryKey: ["workspace"], queryFn: api.workspace }).data?.status;
  const destCheck = useQuery({
    queryKey: ["dest-check"],
    queryFn: api.destCheck,
    enabled: wsStatus === "loaded",
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const stopDestCheck = useMutation({ mutationFn: api.destCheckCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["dest-check"] }) });
  const cleanupJob = useQuery({
    queryKey: ["cleanup-job"],
    queryFn: api.cleanupJob,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const [stopId, setStopId] = useState<number | null>(null);
  const stopIntegrity = useMutation({ mutationFn: api.integrityCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["integrity"] }) });
  const stopAnalysis = useMutation({ mutationFn: api.analysisCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["analysis"] }) });
  const stopLyrics = useMutation({ mutationFn: api.lyricsCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["lyrics"] }) });
  const stopBulkFill = useMutation({ mutationFn: api.bulkFillCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["bulk-fill"] }) });
  const stopCompare = useMutation({ mutationFn: api.compareCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["compare-session"] }) });
  const stopExport = useMutation({
    mutationFn: (id: number) => api.cancelExport(id),
    onSettled: () => {
      setStopId(null);
      void qc.invalidateQueries({ queryKey: ["export-runs"] });
    },
  });

  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const closeWs = useMutation({ mutationFn: () => api.closeWorkspace(), onSuccess: () => void qc.invalidateQueries() });

  const automatic = useQuery({
    queryKey: ["automatic"],
    queryFn: api.automatic,
    refetchInterval: (q) => (q.state.data?.active || q.state.data?.queued ? 4000 : 30_000),
  });

  const jobs: Job[] = [];
  const checking = useIsMutating({ mutationKey: ["purchase-check"] }) > 0;
  const purchase = useQuery({
    queryKey: ["purchase-check"], queryFn: api.purchaseCheck,
    refetchInterval: q => checking || q.state.data ? 750 : false,
  });
  if (checking || purchase.data) {
    const { phase, done, total } = purchase.data ?? { phase: "sources", done: 0, total: 0 };
    jobs.push({
      key: "purchase-check", label: t(`purchases.phase.${phase}`), done, total,
      detail: phase === "folders" ? t("purchases.foldersRead", { n: done })
        : phase === "albums" && total ? t("purchases.albumProgress", { count: `${done}/${total}` })
        : undefined,
    });
  }
  // The first inventory can take a while. Until it finishes, Workspace lists only the albums found so far.
  const partial = useQuery({ queryKey: ["source-preview"], queryFn: api.sourcePreview, enabled: false, gcTime: 0 }).data;
  const loadingCatalog = useIsFetching({ queryKey: ["source-catalog"], predicate: q => q.state.data === undefined }) > 0;
  if (!jobs.length && loadingCatalog && partial && partial.albums.length + partial.standalone.length > 0)
    jobs.push({ key: "source-catalog", label: t("purchases.phase.catalog"), done: 0, total: 0 });
  const scan = useQuery({queryKey: ["library", "scan"], queryFn: api.libraryScan,
    refetchInterval: q => q.state.data?.status === "running" ? 3000 : false});
  const stopScan = useMutation({mutationFn: api.libraryCancel, onSuccess: () => qc.invalidateQueries({queryKey: ["library", "scan"]})});
  if (scan.data?.status === "running") jobs.push({
    key: "library-scan", label: t("nav.library"), done: scan.data.files, total: 0,
    detail: t("common.scanFilesRead", { n: scan.data.files }),
    onStop: () => stopScan.mutate(), stopping: stopScan.isPending,
    link: <Link to="/library" className="link text-xs">{t("common.open")}</Link>,
  });
  const { recent, stop } = useReviews();
  const stopCleanupPreview = useMutation({ mutationFn: (job: { run: number; key: string }) =>
    api.stopPreview(job.run, job.key) });
  for (const review of recent.data ?? []) {
    if (review.status !== "running") continue;
    jobs.push({
      key: "review-" + review.id, label: t(reviewLabels[review.kind]),
      done: review.done, total: review.total,
      link: <Link to="/tools" className="link text-xs">{t("reviews.title")}</Link>,
      onStop: review.kind === "cleanup"
        ? () => stopCleanupPreview.mutate({ run: review.run!, key: review.key! })
        : () => stop.mutate(review.id),
      stopping: stop.isPending || stopCleanupPreview.isPending,
    });
  }
  // DESIGN 14.11: a purchase processed with no one at the keyboard, in its own workspace
  if (automatic.data?.active)
    jobs.push({
      key: "automatic",
      label: t("common.automaticModeName", { name: automatic.data.active.name }),
      done: 0,
      total: 0,
      detail: `${AUTO_STAGES[automatic.data.active.stage] ?? automatic.data.active.stage}${automatic.data.queued ? ` · ${t("common.queuedN", { n: automatic.data.queued })}` : ""}`,
    });
  // ZIP extraction into the staging area (the workspace is "loading"); stopping closes it and removes the partial copy
  if (ws.data?.status === "loading" && ws.data.progress?.stage === "extracting")
    jobs.push({
      key: "extract",
      label: t("common.zipExtraction"),
      done: ws.data.progress.done,
      total: ws.data.progress.total,
      detail: ws.data.progress.total ? `${fmtSize(ws.data.progress.done)} / ${fmtSize(ws.data.progress.total)}` : fmtSize(ws.data.progress.done),
      onStop: () => closeWs.mutate(),
      stopping: closeWs.isPending,
    });
  // other lossless / DSD sources converted to FLAC while the workspace loads (DESIGN 17.2)
  if (ws.data?.status === "loading" && ws.data.progress && ["converting", "splitting"].includes(ws.data.progress.stage))
    jobs.push({
      key: "convert",
      label: t(ws.data.progress.stage === "splitting" ? "loadStage.splitting" : "common.convertingSources"),
      done: ws.data.progress.done,
      total: ws.data.progress.total,
      onStop: () => closeWs.mutate(),
      stopping: closeWs.isPending,
    });
  if (integrity.data?.running) {
    const stopping = stopIntegrity.isPending || !!integrity.data.cancelling;
    jobs.push({
      key: "integrity", label: t("common.integrityCheck"), done: integrity.data.done, total: integrity.data.total,
      onStop: () => stopIntegrity.mutate(), stopping, stopLabel: stopping ? t("common.stoppingCheck") : undefined,
    });
  }
  if (analysis.data?.running)
    jobs.push({ key: "analysis", label: t("common.spectralAnalysis"), done: analysis.data.done, total: analysis.data.total, onStop: () => stopAnalysis.mutate(), stopping: stopAnalysis.isPending });
  if (lyrics.data?.running)
    jobs.push({
      key: "lyrics",
      label: t("lyrics.job"),
      done: lyrics.data.done,
      total: lyrics.data.total,
      current: lyrics.data.current ?? undefined,
      onStop: () => stopLyrics.mutate(),
      stopping: stopLyrics.isPending,
    });
  if (bulkFill.data?.running)
    jobs.push({
      key: "online-fill",
      label: t("bulkFill.job"),
      done: bulkFill.data.done,
      total: bulkFill.data.total,
      current: bulkFill.data.current ?? undefined,
      onStop: () => stopBulkFill.mutate(),
      stopping: stopBulkFill.isPending,
      link: (
        <a href={BULK_FILL_REVIEW_HASH} className="link text-xs" data-testid="job-online-fill-review">
          {t("bulkFill.reviewResults")}
        </a>
      ),
    });
  if (runningRun) {
    const tot = run.data?.totals ?? runningRun.totals;
    jobs.push({
      key: "export",
      label: t("common.exportNamed", { name: runningRun.profile_name }),
      done: tot.done,
      total: tot.total,
      eta: fmtEta(run.data?.eta_seconds ?? runningRun.eta_seconds),
      onStop: () => setStopId(runningRun.id),
      stopping: stopExport.isPending,
      stopLabel: t("common.stopEllipsis"),
      link: (
        <Link to="/export" className="link text-xs">
          {t("common.open")}
        </Link>
      ),
    });
  }
  // Cleanup runs through file and workspace updates without interruption.
  if (cleanupJob.data?.running)
    jobs.push({
      key: "cleanup",
      label: t("cleanup.job", { mode: cleanupJob.data.copy_only ? t("cleanup.copyOriginals") : t.dyn("cleanupMode", cleanupJob.data.mode ?? "") }),
      done: cleanupJob.data.albums_done,
      total: cleanupJob.data.albums_total,
      detail: `${t.dyn("cleanup.phase", cleanupJob.data.phase)}${cleanupJob.data.current ? ` · ${cleanupJob.data.current}` : ""}`,
      link: (
        <Link to="/cleanup" className="link text-xs">
          {t("common.open")}
        </Link>
      ),
    });
  if (folderCheck.data?.running)
    jobs.push({
      key: "folder-check",
      label: t(folderCheck.data.consistency ? "cons.title" : "common.folderCheck"),
      detail: !folderCheck.data.total ? t("ui.inventory", { n: folderCheck.data.counts.found ?? 0 }) : undefined,
      done: folderCheck.data.done,
      total: folderCheck.data.total,
      onStop: () => stopFolderCheck.mutate(),
      stopping: stopFolderCheck.isPending,
      link: (
        <Link to="/tools/folder-check" className="link text-xs">
          {t("common.open")}
        </Link>
      ),
    });
  if (restructure.data?.running)
    jobs.push({
      key: "restructure",
      label: ["scan", "pair", "plan"].includes(restructure.data.phase) ? t("common.folderAnalysis") : t("common.applyStructure"),
      done: restructure.data.done,
      total: restructure.data.total,
      detail: restructure.data.phase === "scan" ? t("common.filesRead", { count: `${restructure.data.done}${restructure.data.total ? `/${restructure.data.total}` : ""}` }) : undefined,
      onStop: () => stopRestructure.mutate(),
      stopping: stopRestructure.isPending,
      link: (
        <Link to="/tools/apply-structure" className="link text-xs">
          {t("common.open")}
        </Link>
      ),
    });
  if (playerCopy.data && playerCopyRunning(playerCopy.data))
    jobs.push({
      key: "player-copy",
      label: t("tools.playerCopy"),
      done: playerCopy.data.done,
      total: playerCopy.data.total,
      onStop: () => stopPlayerCopy.mutate(),
      stopping: stopPlayerCopy.isPending,
      link: <Link to="/tools/player-copy" className="link text-xs">{t("common.open")}</Link>,
    });
  if (destCheck.data?.running)
    jobs.push({
      key: "dest-check",
      label: t("common.destinationCheck"),
      done: destCheck.data.done,
      total: destCheck.data.total,
      onStop: () => stopDestCheck.mutate(),
      stopping: stopDestCheck.isPending,
    });
  if (compare.data?.status === "running" && compare.data.progress)
    jobs.push({ key: "compare", label: t("nav.compare"), done: compare.data.progress.done, total: compare.data.progress.total, onStop: () => stopCompare.mutate(), stopping: stopCompare.isPending, link: <Link to="/tools/compare" className="link text-xs">{t("common.open")}</Link> });

  return {
    jobs,
    confirmStop: (
      <ConfirmDialog
        open={stopId !== null && stopId === runningRun?.id}
        title={t("export.stopTheExport")}
        message={stopExportMessage()}
        confirmLabel={t("export.stopExport2")}
        cancelLabel={t("export.continueTheExport")}
        danger
        busy={stopExport.isPending}
        onConfirm={() => stopId !== null && stopId === runningRun?.id && stopExport.mutate(stopId)}
        onCancel={() => setStopId(null)}
      />
    ),
  };
}

/**
 * Keep the bar in header flow so the ResizeObserver includes it in --header-h.
 */
export function JobsBar() {
  const t = useT();
  const { jobs, confirmStop } = useRunningJobs();
  return (
    <>
      {jobs.length > 0 && (
        <div
          data-testid="jobs-bar"
          role="status"
          aria-label={t("common.jobsInProgress")}
          className="relative z-10 max-h-[30vh] overflow-auto border-b border-sky-200 bg-sky-50/95 shadow-sm backdrop-blur dark:border-sky-900 dark:bg-sky-950/90"
        >
          <div className="mx-auto flex max-w-[1600px] flex-wrap gap-x-8 gap-y-1 px-4 py-1">
            {jobs.map(j => {
              const known = j.total > 0;
              const count = j.detail ?? (known
                ? `${j.done}/${j.total}${j.eta ? ` · ${j.eta}` : ""}`
                : j.done ? t("common.jobItems", { n: j.done }) : t("common.inProgress"));
              const detail = j.current ? `${count} · ${j.current}` : count;
              return (
                <div key={j.key} role="group" aria-label={j.label} data-testid={`job-${j.key}`}
                  className="flex min-h-8 min-w-0 max-w-md flex-[1_1_24rem] items-center gap-3 text-xs">
                  <Spinner size={14} className="shrink-0 text-sky-700 motion-reduce:animate-none dark:text-sky-300" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      <span className="min-w-0 truncate font-medium" title={j.label}>{j.label}</span>
                      <span className="min-w-0 truncate text-zinc-600 tabular-nums dark:text-zinc-400" title={detail}>
                        {detail}
                      </span>
                    </div>
                    {known && <Progress className="mt-1" size="sm" done={j.done} total={j.total} ariaLabel={j.label} />}
                  </div>
                  {j.link}
                  {j.onStop && (
                    <Button size="sm" icon={CircleStop} onClick={j.onStop} disabled={j.stopping} title={t("common.stopsTheCurrent")}>
                      {j.stopLabel ?? t("common.stop")}
                    </Button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
      {confirmStop}
    </>
  );
}

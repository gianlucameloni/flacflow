import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { AnalysisState, AuditStatus, ExportRun, IntegrityState, Progress, WorkspaceInfo } from "./types";

/** Subscribes to the backend SSE stream and keeps TanStack Query caches fresh. */
export function useServerEvents() {
  const qc = useQueryClient();
  useEffect(() => {
    const es = new EventSource("api/events");
    es.addEventListener("workspace.progress", (e) => {
      const progress = JSON.parse((e as MessageEvent).data) as Progress;
      qc.setQueryData<WorkspaceInfo>(["workspace"], (prev) =>
        prev && prev.status === "loading" ? { ...prev, progress } : prev,
      );
    });
    es.addEventListener("workspace.changed", () => {
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["album-tracks"] });
      void qc.invalidateQueries({ queryKey: ["all-tracks"] });
    });
    es.addEventListener("history.changed", () => {
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["album-tracks"] });
      void qc.invalidateQueries({ queryKey: ["all-tracks"] });
    });
    // export: the progress event carries the live snapshot of the run
    es.addEventListener("export.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Partial<ExportRun> & { run_id: number };
      qc.setQueryData<ExportRun>(["export-run", d.run_id], (prev) =>
        prev && prev.status === "running" ? { ...prev, ...d } : prev,
      );
    });
    es.addEventListener("export.started", () => void qc.invalidateQueries({ queryKey: ["export-runs"] }));
    es.addEventListener("export.finished", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as { run_id: number };
      void qc.invalidateQueries({ queryKey: ["export-run", d.run_id] });
      void qc.invalidateQueries({ queryKey: ["export-runs"] });
      // the "già esportato" marks (album list, folder browser, history) changed with this run
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["browse"] });
      void qc.invalidateQueries({ queryKey: ["export-history"] });
      void qc.invalidateQueries({ queryKey: ["history-files"] });
    });
    // integrity check: live progress; row data refreshed at most once a second
    let timer: number | undefined;
    const refreshRows = () => {
      if (timer !== undefined) return;
      timer = window.setTimeout(() => {
        timer = undefined;
        void qc.invalidateQueries({ queryKey: ["albums"] });
        void qc.invalidateQueries({ queryKey: ["album-tracks"] });
        void qc.invalidateQueries({ queryKey: ["all-tracks"] });
        void qc.invalidateQueries({ queryKey: ["integrity"] });
        void qc.invalidateQueries({ queryKey: ["analysis"] });
      }, 800);
    };
    es.addEventListener("integrity.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Pick<IntegrityState, "running" | "done" | "total">;
      qc.setQueryData<IntegrityState>(["integrity"], (prev) => (prev ? { ...prev, ...d } : prev));
    });
    es.addEventListener("integrity.changed", refreshRows);
    es.addEventListener("integrity.finished", () => {
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["album-tracks"] });
      void qc.invalidateQueries({ queryKey: ["all-tracks"] });
      void qc.invalidateQueries({ queryKey: ["integrity"] });
    });
    // spectral analysis: same scheme as the integrity check
    es.addEventListener("analysis.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Pick<AnalysisState, "running" | "done" | "total">;
      qc.setQueryData<AnalysisState>(["analysis"], (prev) => (prev ? { ...prev, ...d } : prev));
    });
    es.addEventListener("analysis.changed", refreshRows);
    es.addEventListener("analysis.finished", () => {
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["album-tracks"] });
      void qc.invalidateQueries({ queryKey: ["all-tracks"] });
      void qc.invalidateQueries({ queryKey: ["analysis"] });
    });
    // export audit: live progress in the jobs bar, results refresh the Storico
    es.addEventListener("audit.started", () => void qc.invalidateQueries({ queryKey: ["audit"] }));
    es.addEventListener("audit.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Partial<AuditStatus>;
      qc.setQueryData<AuditStatus>(["audit"], (prev) => (prev ? { ...prev, ...d } : (d as AuditStatus)));
    });
    es.addEventListener("audit.finished", () => {
      void qc.invalidateQueries({ queryKey: ["audit"] });
      void qc.invalidateQueries({ queryKey: ["export-history"] });
      void qc.invalidateQueries({ queryKey: ["history-files"] });
      void qc.invalidateQueries({ queryKey: ["history-search"] });
    });
    // validation screen
    for (const ev of ["compare.started", "compare.progress", "compare.changed"])
      es.addEventListener(ev, () => void qc.invalidateQueries({ queryKey: ["compare-session"] }));
    es.addEventListener("compare.finished", () => {
      void qc.invalidateQueries({ queryKey: ["compare-session"] });
      void qc.invalidateQueries({ queryKey: ["compare-report"] });
    });
    es.addEventListener("purchases.changed", () => void qc.invalidateQueries({ queryKey: ["purchases"] }));
    // After a reconnect we may have missed events.
    es.addEventListener("hello", () => void qc.invalidateQueries());
    return () => {
      window.clearTimeout(timer);
      es.close();
    };
  }, [qc]);
}

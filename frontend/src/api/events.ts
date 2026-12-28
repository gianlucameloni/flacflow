import { useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type { AlbumSummary, AlbumTracks, AllTracks, TrackView } from "./types";
import { useEffect, useState } from "react";
import { toast } from "../components/Toast";
import { tMsg, translate, useLang } from "../i18n";
import { BULK_FILL_REVIEW_HASH } from "../hooks/useBulkFill";
import { refreshAfterHistory } from "./historyQueue";
import type { BulkFillState, CleanupJobState, LyricsState, AnalysisState, DestCheckState, FolderCheckState, RestructureState, ExportRun, IntegrityState, Progress, WorkspaceInfo } from "./types";

/** Subscribes to the backend SSE stream and keeps TanStack Query caches fresh. */
export function useServerEvents() {
  const qc = useQueryClient();
  const lang = useLang();
  const [disconnected, setDisconnected] = useState(false);
  useEffect(() => {
    // EventSource cannot send headers: the language travels as a query parameter (same meaning as X-FlacFlow-Lang)
    const es = new EventSource(`api/events?lang=${lang}`);
    for (const event of ["reviews.changed", "workspace.changed"]) {
      es.addEventListener(event, () => void qc.invalidateQueries({queryKey: ["reviews"]}));
    }
    es.addEventListener("workspace.progress", (e) => {
      const progress = JSON.parse((e as MessageEvent).data) as Progress;
      qc.setQueryData<WorkspaceInfo>(["workspace"], (prev) =>
        prev && prev.status === "loading" ? { ...prev, progress } : prev,
      );
    });
    const clearCleanup = () => {
      qc.removeQueries({ queryKey: ["cleanup-draft"] });
      qc.removeQueries({ queryKey: ["cleanup-preview"], type: "inactive" });
      void qc.invalidateQueries({ queryKey: ["cleanup-preview"], refetchType: "none" });
    };
    es.addEventListener("export.started", clearCleanup);
    es.addEventListener("cleanup.finished", clearCleanup);
    es.addEventListener("workspace.changed", () => {
      clearCleanup();
      void qc.invalidateQueries({ queryKey: ["suspended"] });
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      void qc.invalidateQueries({ queryKey: ["source-catalog"] });
      // workspace first: the queries scoped to it are enabled only while it is loaded (no 404 on a closed one)
      void qc.invalidateQueries({ queryKey: ["workspace"] }).then(() => {
        void qc.invalidateQueries({ queryKey: ["edit-timeline"] });
        void qc.invalidateQueries({ queryKey: ["albums"] });
        void qc.invalidateQueries({ queryKey: ["album-tracks"] });
        void qc.invalidateQueries({ queryKey: ["all-tracks"] });
      });
    });
    // automatic mode (DESIGN 14.11): the job bar, the bell and the history follow its outcome
    es.addEventListener("automatic.changed", () => {
      void qc.invalidateQueries({ queryKey: ["automatic"] });
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      void qc.invalidateQueries({ queryKey: ["source-catalog"] });
      void qc.invalidateQueries({ queryKey: ["export-history"] });
    });
    es.addEventListener("history.changed", () => refreshAfterHistory(qc));
    // export: the progress event carries the live snapshot of the run
    es.addEventListener("export.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Partial<ExportRun> & { run_id: number };
      qc.setQueryData<ExportRun>(["export-run", d.run_id], (prev) =>
        prev && prev.status === "running" ? { ...prev, ...d } : prev,
      );
    });
    es.addEventListener("export.media", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as { run_id: number };
      void qc.invalidateQueries({ queryKey: ["export-run", d.run_id] });
      void qc.invalidateQueries({ queryKey: ["media-servers"] });
    });
    es.addEventListener("export.hooks", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as { run_id: number };
      void qc.invalidateQueries({ queryKey: ["export-run", d.run_id] });
    });
    es.addEventListener("player-copy.changed", () => void qc.invalidateQueries({ queryKey: ["player-copy"] }));
    es.addEventListener("export.started", () => void qc.invalidateQueries({ queryKey: ["export-runs"] }));
    es.addEventListener("export.finished", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as { run_id: number };
      void qc.invalidateQueries({ queryKey: ["export-run", d.run_id] });
      void qc.invalidateQueries({ queryKey: ["export-runs"] });
      // what counts as "unexported changes" (workspace, album list) and the history changed with this run
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["export-history"] });
      void qc.invalidateQueries({ queryKey: ["history-files"] });
      void qc.invalidateQueries({ queryKey: ["export-plan"] });
    });
    // Batch verdicts independently of progress. Discard responses after a workspace change
    // or final reconciliation, including requests that were in flight when Stop was clicked.
    function subscribeChecks(kind: "integrity" | "analysis") {
      let generation = 0;
      const pending = new Set<number>();
      let verdictTimer: number | undefined;
      let fetching = false;
      const resetVerdicts = () => {
        generation++;
        pending.clear();
        window.clearTimeout(verdictTimer);
        verdictTimer = undefined;
      };
      es.addEventListener("workspace.changed", resetVerdicts);
      const scheduleVerdicts = () => {
        if (fetching || verdictTimer !== undefined || !pending.size) return;
        verdictTimer = window.setTimeout(async () => {
          verdictTimer = undefined;
          const batch = [...pending];
          pending.clear();
          const current = generation;
          fetching = true;
          try {
            const delta = await api.checkUpdates(kind, batch);
            if (current !== generation) return;
            const album = (a: AlbumSummary) => {
              const patch = delta.albums[a.id];
              return patch ? { ...a, ...patch } : a;
            };
            const track = <T extends TrackView>(t: T) => {
              const patch = delta.tracks[t.id];
              return patch ? { ...t, ...patch } : t;
            };
            qc.setQueryData<AlbumSummary[]>(["albums"], rows => rows?.map(album));
            qc.setQueriesData<AlbumTracks>({ queryKey: ["album-tracks"] }, old =>
              old && delta.albums[old.album.id] ? { album: album(old.album), tracks: old.tracks.map(track) } : old);
            qc.setQueryData<AllTracks>(["all-tracks"], old => old && { ...old, tracks: old.tracks.map(track) });
          } catch {
            // A final refresh also reconciles missed events after network errors.
          } finally {
            fetching = false;
            scheduleVerdicts();
          }
        }, 800);
      };
      es.addEventListener(`${kind}.changed`, e => {
        const { ids } = JSON.parse((e as MessageEvent).data) as { ids: number[] };
        for (const id of ids) pending.add(id);
        scheduleVerdicts();
      });
      es.addEventListener(`${kind}.finished`, resetVerdicts);
      return resetVerdicts;
    }
    const resetIntegrity = subscribeChecks("integrity");
    const resetAnalysis = subscribeChecks("analysis");

    es.addEventListener("integrity.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Pick<IntegrityState, "running" | "done" | "total">;
      qc.setQueryData<IntegrityState>(["integrity"], (prev) => (prev ? { ...prev, ...d } : prev));
    });
    es.addEventListener("integrity.finished", () => {
      void qc.invalidateQueries({ queryKey: ["albums"], exact: true });
      void qc.invalidateQueries({ queryKey: ["album-tracks"] });
      void qc.invalidateQueries({ queryKey: ["all-tracks"] });
      void qc.invalidateQueries({ queryKey: ["integrity"] });
    });
    // Spectral analysis
    es.addEventListener("analysis.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Pick<AnalysisState, "running" | "done" | "total">;
      qc.setQueryData<AnalysisState>(["analysis"], (prev) => (prev ? { ...prev, ...d } : prev));
    });
    es.addEventListener("analysis.finished", () => {
      void qc.invalidateQueries({ queryKey: ["albums"], exact: true });
      void qc.invalidateQueries({ queryKey: ["album-tracks"] });
      void qc.invalidateQueries({ queryKey: ["all-tracks"] });
      void qc.invalidateQueries({ queryKey: ["analysis"] });
    });
    // lyrics from LRCLIB: progress in the jobs bar, the summary as a toast, new tags in the grid
    es.addEventListener("lyrics.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as LyricsState;
      qc.setQueryData<LyricsState>(["lyrics"], (prev) => (prev ? { ...prev, ...d } : d));
    });
    es.addEventListener("lyrics.finished", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as LyricsState;
      qc.setQueryData<LyricsState>(["lyrics"], d);
      const s = d.last?.summary;
      if (s) {
        const text = translate("lyrics.done", { found: s.found, synced: s.synced, instrumental: s.instrumental, notFound: s.not_found, errors: s.errors, skipped: s.skipped_existing });
        toast(d.last?.cancelled ? `${translate("lyrics.stopped")} ${text}` : text, s.errors > 0 || d.last?.error ? "warn" : "info");
      }
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["album-tracks"] });
      void qc.invalidateQueries({ queryKey: ["all-tracks"] });
      void qc.invalidateQueries({ queryKey: ["history"] });
    });
    // bulk online fill (DESIGN 18.20): progress in the jobs bar; when it ends a toast offers the review
    es.addEventListener("onlinefill.progress", (e) => {
      qc.setQueryData<BulkFillState>(["bulk-fill"], JSON.parse((e as MessageEvent).data) as BulkFillState);
    });
    es.addEventListener("onlinefill.finished", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as BulkFillState;
      qc.setQueryData<BulkFillState>(["bulk-fill"], d);
      if (d.error) toast(tMsg(d.error), "error");
      else if (d.items.length > 0)
        toast(translate("bulkFill.done", { matched: d.summary.matched, needsLook: d.summary.needs_look }), "info", {
          label: translate("bulkFill.reviewResults"),
          onClick: () => {
            window.location.hash = BULK_FILL_REVIEW_HASH;
          },
        });
    });
    // verifica cartella: live progress in the jobs bar
    es.addEventListener("foldercheck.started", () => void qc.invalidateQueries({ queryKey: ["folder-check"] }));
    es.addEventListener("foldercheck.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Partial<FolderCheckState>;
      qc.setQueryData<FolderCheckState>(["folder-check"], (prev) => (prev ? { ...prev, ...d } : (d as FolderCheckState)));
    });
    es.addEventListener("foldercheck.finished", () => {
      void qc.invalidateQueries({ queryKey: ["folder-check"] });
      void qc.invalidateQueries({ queryKey: ["folder-check-report"] });
      void qc.invalidateQueries({ queryKey: ["folder-check-schedule"] });
    });
    // cleanup (a background job): live progress on the cleanup page and in the jobs bar; the report comes with the final state
    es.addEventListener("cleanup.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Partial<CleanupJobState>;
      qc.setQueryData<CleanupJobState>(["cleanup-job"], (prev) => (prev ? { ...prev, ...d } : prev));
    });
    es.addEventListener("cleanup.finished", () => void qc.invalidateQueries({ queryKey: ["cleanup-job"] }));
    // applica struttura: live progress in the jobs bar
    es.addEventListener("restructure.started", () => void qc.invalidateQueries({ queryKey: ["restructure"] }));
    es.addEventListener("restructure.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Partial<RestructureState>;
      qc.setQueryData<RestructureState>(["restructure"], (prev) => (prev ? { ...prev, ...d } : (d as RestructureState)));
    });
    es.addEventListener("restructure.finished", () => {
      void qc.invalidateQueries({ queryKey: ["restructure"] });
      void qc.invalidateQueries({ queryKey: ["restructure-report"] });
      void qc.invalidateQueries({ queryKey: ["export-history"] });
    });
    es.addEventListener("library.progress", e => {
      qc.setQueryData(["library", "scan"], JSON.parse((e as MessageEvent).data));
    });
    es.addEventListener("library.changed", () => {
      void qc.invalidateQueries({ queryKey: ["library"] });
      void qc.invalidateQueries({ queryKey: ["albums"] });
    });
    // destination check: progress in the jobs bar, results on the albums and in the export preview
    es.addEventListener("destcheck.progress", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as Partial<DestCheckState>;
      qc.setQueryData<DestCheckState>(["dest-check"], (prev) => (prev ? { ...prev, ...d } : prev));
    });
    for (const ev of ["destcheck.finished", "destcheck.changed"]) {
      es.addEventListener(ev, () => {
        void qc.invalidateQueries({ queryKey: ["dest-check"] });
        void qc.invalidateQueries({ queryKey: ["albums"] });
        void qc.invalidateQueries({ queryKey: ["album-tracks"] });
        void qc.invalidateQueries({ queryKey: ["export-plan"] });
      });
    }
    // validation screen
    for (const ev of ["compare.started", "compare.progress", "compare.changed"])
      es.addEventListener(ev, () => void qc.invalidateQueries({ queryKey: ["compare-session"] }));
    es.addEventListener("compare.finished", () => {
      void qc.invalidateQueries({ queryKey: ["compare-session"] });
      void qc.invalidateQueries({ queryKey: ["compare-report"] });
    });
    es.addEventListener("purchases.check", () => {
      void qc.invalidateQueries({ queryKey: ["purchase-check"] });
    });
    es.addEventListener("purchases.changed", () => {
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      void qc.invalidateQueries({ queryKey: ["source-catalog"] });
    });
    // After a reconnect we may have missed events.
    let missedEvents = false;
    es.onerror = () => {
      missedEvents = true;
      setDisconnected(true);
    };
    es.addEventListener("hello", () => {
      setDisconnected(false);
      if (missedEvents) {
        // A dropped event stream must not turn a reconnect into a manual cleanup recheck.
        void qc.invalidateQueries({ predicate: query => query.queryKey[0] !== "cleanup-preview" });
      }
      missedEvents = false;
    });
    return () => {
      resetIntegrity();
      resetAnalysis();
      es.close();
    };
  }, [qc, lang]);
  return disconnected;
}

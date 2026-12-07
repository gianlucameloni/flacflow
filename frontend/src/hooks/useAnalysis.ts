import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { translate } from "../i18n";
import { toast } from "../components/Toast";
import { useWorkspaceLoaded } from "./useWorkspaceLoaded";

/** Live state of the analysis job (kept fresh by the SSE handlers in api/events.ts). */
export function useAnalysisState() {
  const loaded = useWorkspaceLoaded();
  return useQuery({
    enabled: loaded,
    queryKey: ["analysis"],
    queryFn: api.analysis,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
}

export function useAnalysisRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.analysisRun,
    onSuccess: (r) => {
      toast(r.queued > 0 ? translate("common.analysisStartedOn", { n: r.queued }) : translate("common.noTrackToAnalyse"), r.queued > 0 ? "info" : "warn");
      void qc.invalidateQueries({ queryKey: ["analysis"] });
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
}

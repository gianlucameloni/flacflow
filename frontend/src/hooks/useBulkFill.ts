import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { toast } from "../components/Toast";
import { translate } from "../i18n";
import { useWorkspaceLoaded } from "./useWorkspaceLoaded";

/** Live state of the bulk online fill job (kept fresh by the SSE handlers in api/events.ts; DESIGN 18.20). */
export function useBulkFillState() {
  const loaded = useWorkspaceLoaded();
  return useQuery({
    enabled: loaded,
    queryKey: ["bulk-fill"],
    queryFn: api.bulkFill,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
}

/** Start the job for one tag (`["GENRE"]`) or for every fillable tag missing (`null`). */
export function useBulkFillStart(onStarted?: () => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tags: string[] | null) => api.bulkFillStart({ tags }),
    onSuccess: (r) => {
      toast(translate("bulkFill.started", { n: r.total }), "info");
      void qc.invalidateQueries({ queryKey: ["bulk-fill"] });
      onStarted?.();
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
}

/** The URL of the review dialog (also what the "Review results" toast opens). */
export const BULK_FILL_REVIEW_HASH = "#/?bulkfill=1";

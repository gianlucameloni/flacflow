import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { plural } from "../lib";
import { toast } from "../components/Toast";
import { useWorkspaceLoaded } from "./useWorkspaceLoaded";

/** Live state of the integrity job (kept fresh by the SSE handlers in api/events.ts). */
export function useIntegrityState() {
  const loaded = useWorkspaceLoaded();
  return useQuery({
    enabled: loaded,
    queryKey: ["integrity"],
    queryFn: api.integrity,
    // a fallback in case SSE is blocked while a job runs
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
}

export function useIntegrityCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.integrityCheck,
    onSuccess: (r) => {
      toast(r.queued > 0 ? `Verifica integrità avviata su ${plural(r.queued, "traccia", "tracce")}` : "Nessuna traccia da verificare", r.queued > 0 ? "info" : "warn");
      void qc.invalidateQueries({ queryKey: ["integrity"] });
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
}

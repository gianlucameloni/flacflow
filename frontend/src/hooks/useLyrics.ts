import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { LyricsRequest } from "../api/types";
import { translate } from "../i18n";
import { toast } from "../components/Toast";
import { useWorkspaceLoaded } from "./useWorkspaceLoaded";

/** Live state of the lyrics job (kept fresh by the SSE handlers in api/events.ts). */
export function useLyricsState() {
  const loaded = useWorkspaceLoaded();
  return useQuery({
    enabled: loaded,
    queryKey: ["lyrics"],
    queryFn: api.lyrics,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
}

export function useLyricsFetch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: LyricsRequest) => api.lyricsFetch(b),
    onSuccess: (r) => {
      toast(translate("lyrics.started", { n: r.total }), "info");
      void qc.invalidateQueries({ queryKey: ["lyrics"] });
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
}

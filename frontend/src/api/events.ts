import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { Progress, WorkspaceInfo } from "./types";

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
    // After a reconnect we may have missed events.
    es.addEventListener("hello", () => void qc.invalidateQueries());
    return () => es.close();
  }, [qc]);
}

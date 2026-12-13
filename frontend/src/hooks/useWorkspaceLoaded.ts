import { useQuery, type QueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { WorkspaceInfo } from "../api/types";

/** True once a workspace is open and fully loaded: workspace-scoped queries are gated on it (no 404 noise). */
export function useWorkspaceLoaded(): boolean {
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  return ws.data?.status === "loaded";
}

/** Query keys that only exist while a workspace is open. */
export const WORKSPACE_KEYS = ["edit-timeline", "timeline-details", "albums", "album-tracks", "all-tracks", "integrity", "analysis", "dest-check"];

/**
 * The workspace is going away (closed, or removed by the cleanup): mark it empty at once and drop what depended on it,
 * so the queries gated on `useWorkspaceLoaded` stop and nothing asks the server for a workspace that is gone (no 404 noise).
 */
export function markWorkspaceClosed(qc: QueryClient): void {
  qc.setQueryData<WorkspaceInfo>(["workspace"], { status: "empty" });
  for (const k of WORKSPACE_KEYS) {
    void qc.cancelQueries({ queryKey: [k] });
    qc.removeQueries({ queryKey: [k] });
  }
}

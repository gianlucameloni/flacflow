import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

/** True once a workspace is open and fully loaded: workspace-scoped queries are gated on it (no 404 noise). */
export function useWorkspaceLoaded(): boolean {
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  return ws.data?.status === "loaded";
}

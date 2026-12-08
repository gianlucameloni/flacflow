import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export interface FlowStatus {
  loaded: boolean;
  albums: number;
  modified: number;
  /** albums still to export (the latest, not yet cleaned run counts its clean albums as done) */
  todo: number;
  exported: number;
  /** a finished run waits for cleanup */
  toClean: boolean;
}

/** Live counts of the workspace → export → cleanup flow, shown as badges in the navigation. */
export function useFlowStatus(): FlowStatus {
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const loaded = ws.data?.status === "loaded";
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: loaded });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: loaded });
  const list = albums.data ?? [];
  const latest = runs.data?.[0];
  const toClean = !!latest && latest.status === "done" && !latest.cleanup && latest.totals.written + latest.totals.verified + latest.totals.skipped > 0;
  const exportedIds = new Set(
    toClean ? latest.albums.filter((a) => a.written + a.verified + a.skipped > 0 && a.error === 0 && a.verify_failed === 0).map((a) => a.album_id) : [],
  );
  const todo = list.filter((a) => !exportedIds.has(a.id) || a.unexported_changes > 0).length;
  return {
    loaded,
    albums: list.length,
    modified: list.filter((a) => a.modified_tracks > 0).length,
    todo,
    exported: list.length - todo,
    toClean,
  };
}

import { type UseQueryResult, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export interface FlowStatus {
  loaded: boolean;
  /** the album and run lists have arrived (the counts below are final) */
  ready: boolean;
  /** what `ready` waits for, to show a failure with its retry */
  queries: UseQueryResult<unknown>[];
  albums: number;
  modified: number;
  /** albums still to export (the latest, not yet cleaned run counts its clean albums as done) */
  todo: number;
  exported: number;
  /** a finished run waits for cleanup */
  toClean: boolean;
  workspacePath: "/" | "/cleanup";
  /** albums of the latest finished run changed again after it: the export has to be redone */
  stale: boolean;
}

/** Live counts of the workspace → export → cleanup flow, shown as the badge of the navigation and by the in-page steps. */
export function useFlowStatus(): FlowStatus {
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const loaded = ws.data?.status === "loaded";
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: loaded });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: loaded });
  const list = (albums.data ?? []).filter((a) => a.version_status !== "excluded");
  const latest = runs.data?.[0];
  const toClean = !!latest && latest.status === "done" && !latest.cleanup && latest.totals.written + latest.totals.verified + latest.totals.skipped > 0;
  const exportedIds = new Set(
    toClean ? latest.albums.filter((a) => a.written + a.verified + a.skipped > 0 && a.error === 0 && a.verify_failed === 0).map((a) => a.album_id) : [],
  );
  const todo = list.filter((a) => !exportedIds.has(a.id) || a.unexported_changes > 0).length;
  const stale = list.some((a) => exportedIds.has(a.id) && a.unexported_changes > 0);
  return {
    loaded,
    ready: !loaded || (albums.data !== undefined && runs.data !== undefined),
    queries: [ws, albums, runs],
    albums: list.length,
    modified: list.filter((a) => a.modified_tracks > 0).length,
    todo,
    exported: list.length - todo,
    toClean,
    workspacePath: loaded && toClean && albums.data && todo === 0 ? "/cleanup" : "/",
    stale,
  };
}

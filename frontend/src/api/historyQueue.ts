import type { QueryClient } from "@tanstack/react-query";
import type { HistoryResult } from "./types";

type Operation = "edit" | "navigate";

let tail: Promise<HistoryResult | null> = Promise.resolve(null);
let pending: Operation | null = null;
let latest: HistoryResult | null = null;
const listeners = new Set<() => void>();

export function subscribeHistory(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export const pendingHistory = () => pending;
export const isLatestEdit = (result: HistoryResult) => result === latest;

/** Reserve a place synchronously. A queued Undo receives the actual outcome of the edit before it,
 * including failures and no-ops, so it can never fall through to an earlier edit. */
export function enqueueHistory<T extends HistoryResult | null>(
  kind: Operation,
  operation: (previous: HistoryResult | null) => Promise<T>,
): Promise<T> {
  const run = tail.then(operation);
  const settled = run.catch(() => null);
  tail = settled;
  pending = kind;
  latest = null;
  for (const listener of listeners) listener();
  void settled.then((result) => {
    if (tail !== settled) return;
    pending = null;
    latest = kind === "edit" ? result : null;
    for (const listener of listeners) listener();
  });
  return run;
}

// A read of the intermediate server state would replace later optimistic edits still in the queue.
const deferredRefresh = new Map<QueryClient, boolean>();

export function refreshAfterHistory(qc: QueryClient, all = false) {
  if (pending) {
    deferredRefresh.set(qc, all || !!deferredRefresh.get(qc));
    return;
  }
  if (all) void qc.invalidateQueries();
  else {
    for (const key of ["cleanup-preview", "workspace", "edit-timeline", "albums", "album-tracks", "all-tracks"])
      void qc.invalidateQueries({ queryKey: [key] });
  }
}

subscribeHistory(() => {
  if (pending) return;
  for (const [qc, all] of deferredRefresh) refreshAfterHistory(qc, all);
  deferredRefresh.clear();
});

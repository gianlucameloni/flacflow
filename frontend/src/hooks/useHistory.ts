import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useSyncExternalStore } from "react";
import { api } from "../api/client";
import { isLatestEdit, pendingHistory, subscribeHistory, refreshAfterHistory } from "../api/historyQueue";
import type { HistoryResult } from "../api/types";
import { toast } from "../components/Toast";
import { isTextEntry } from "../grid/tags";
import { tMsg, translate } from "../i18n";

/** Fired after an undo / redo: pages holding derived state (the export plan) drop it. */
export const HISTORY_EVENT = "flacflow:history-undone";
export function applyHistoryResult(qc: QueryClient, result: HistoryResult) {
  qc.setQueryData(["workspace"], result.workspace);
  window.dispatchEvent(new Event(HISTORY_EVENT));
}

let undoToast: { revision: string; revoke: () => void } | undefined;

function retireUndoToast() {
  undoToast?.revoke();
  undoToast = undefined;
}

subscribeHistory(() => {
  if (pendingHistory()) retireUndoToast();
});

async function navigate(qc: QueryClient, action: "undo" | "redo", revision?: string | null, undoneText?: string) {
  if (pendingHistory() === "navigate") return;
  try {
    const res = await (action === "undo" ? api.undo(revision) : api.redo(revision));
    if (!res) return; // the preceding queued write failed or produced no changeset
    applyHistoryResult(qc, res);
    const label = res.changeset ? tMsg(res.changeset.label) : translate("workspace.lastChange");
    toast(undoneText ?? translate(action === "undo" ? "workspace.undone" : "workspace.redone", { label }));
  } catch (err) {
    toast(err instanceof Error ? err.message : String(err), "error");
  } finally {
    refreshAfterHistory(qc, true);
  }
}

/** Only the write that produced this toast may be undone, even if a different tab edits the workspace. */
export function toastUndoable(qc: QueryClient, result: HistoryResult, text: string, undoneText?: string) {
  const revision = result.changeset?.revision;
  if (!revision || !isLatestEdit(result) || result.workspace.undo_revision !== revision) {
    toast(text);
    return;
  }
  retireUndoToast();
  qc.setQueryData(["workspace"], result.workspace);
  const revoke = toast(text, "info", {
    label: translate("workspace.undo"),
    onClick: () => {
      if (isLatestEdit(result) && undoToast?.revision === revision) void navigate(qc, "undo", revision, undoneText);
    },
  });
  undoToast = { revision, revoke };
}

/** Undo / redo actions + current history state (labels for tooltips). */
export function useHistory() {
  const qc = useQueryClient();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const pending = useSyncExternalStore(subscribeHistory, pendingHistory);
  const w = ws.data;
  useEffect(() => {
    if (undoToast && w && undoToast.revision !== w.undo_revision) retireUndoToast();
  }, [w]);
  return {
    workspace: w,
    canUndo: pending === "edit" || (pending === null && !!w?.can_undo),
    canRedo: pending === null && !!w?.can_redo && !!w.redo_revision,
    undo: () => void navigate(qc, "undo", w?.undo_revision),
    redo: () => void navigate(qc, "redo", w?.redo_revision),
  };
}

/** Routes where the history shortcuts (and the undo / redo buttons) apply: Workspace and album pages. */
export const isHistoryRoute = (pathname: string) => pathname === "/" || pathname.startsWith("/album/");

/**
 * Global ⌘Z / ⇧⌘Z (Ctrl on other platforms, also Ctrl+Y), active only on the Workspace and album
 * routes (`enabled`). It never fires while typing in a text field (the browser's own text undo applies
 * there) or while a modal dialog is open.
 */
export function useUndoShortcuts(enabled: boolean) {
  const h = useHistory();
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      const isUndo = k === "z" && !e.shiftKey;
      const isRedo = (k === "z" && e.shiftKey) || (k === "y" && e.ctrlKey && !e.metaKey);
      if (!isUndo && !isRedo) return;
      if (isTextEntry(e.target) || document.querySelector("dialog[open]")) return;
      e.preventDefault();
      if (isUndo && h.canUndo) h.undo();
      if (isRedo && h.canRedo) h.redo();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
}

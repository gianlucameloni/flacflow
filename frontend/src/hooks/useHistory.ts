import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "../api/client";
import type { WorkspaceInfo } from "../api/types";
import { toast } from "../components/Toast";
import { isTextEntry } from "../grid/tags";
import { tMsg, translate } from "../i18n";

/** Fired after an undo / redo: pages holding derived state (the export plan) drop it. */
export const HISTORY_EVENT = "flacflow:history-undone";
const announce = () => window.dispatchEvent(new Event(HISTORY_EVENT));

/** Toast with an "Annulla modifica" action that undoes the last changeset (mass removals, paste). */
export function toastUndoable(qc: QueryClient, text: string, undoneText?: string) {
  toast(text, "info", {
    label: translate("workspace.undo"),
    onClick: () => {
      const label = qc.getQueryData<WorkspaceInfo>(["workspace"])?.undo_label;
      void api.undo().then(
        () => {
          toast(undoneText ?? translate("workspace.undone", { label: label ? tMsg(label) : translate("workspace.lastChange") }));
          announce();
          void qc.invalidateQueries();
        },
        (err: unknown) => toast(err instanceof Error ? err.message : String(err), "error"),
      );
    },
  });
}

/** Undo / redo mutations + current history state (labels for tooltips). */
export function useHistory() {
  const qc = useQueryClient();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const refresh = () => void qc.invalidateQueries();
  const onError = (e: Error) => toast(e.message, "error");
  const undo = useMutation({
    mutationFn: api.undo,
    onSuccess: () => {
      toast(translate("workspace.undone", { label: tMsg(ws.data?.undo_label) }));
      announce();
      refresh();
    },
    onError,
  });
  const redo = useMutation({
    mutationFn: api.redo,
    onSuccess: () => {
      toast(translate("workspace.redone", { label: tMsg(ws.data?.redo_label) }));
      announce();
      refresh();
    },
    onError,
  });
  const w = ws.data;
  return {
    workspace: w,
    canUndo: !!w?.can_undo && !undo.isPending,
    canRedo: !!w?.can_redo && !redo.isPending,
    undo: () => undo.mutate(),
    redo: () => redo.mutate(),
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

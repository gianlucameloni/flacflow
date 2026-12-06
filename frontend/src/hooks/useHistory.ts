import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "../api/client";
import { toast } from "../components/Toast";
import { isTextEntry } from "../grid/tags";

/** Toast with an "Annulla modifica" action that undoes the last changeset (mass removals, paste). */
export function toastUndoable(qc: QueryClient, text: string, undoneText = "Modifica annullata") {
  toast(text, "info", {
    label: "Annulla modifica",
    onClick: () => {
      void api.undo().then(
        () => {
          toast(undoneText);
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
      toast(`Annullato: ${ws.data?.undo_label ?? ""}`);
      refresh();
    },
    onError,
  });
  const redo = useMutation({
    mutationFn: api.redo,
    onSuccess: () => {
      toast(`Ripetuto: ${ws.data?.redo_label ?? ""}`);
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

/**
 * Global ⌘Z / ⇧⌘Z (Ctrl on other platforms, also Ctrl+Y). Mounted once in the layout. It never
 * fires while typing in a text field (the browser's own text undo applies there) or while a modal
 * dialog is open.
 */
export function useUndoShortcuts() {
  const h = useHistory();
  useEffect(() => {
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

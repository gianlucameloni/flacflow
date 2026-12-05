import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "../api/client";

/** Undo/Redo buttons (tooltips show the history label) + ⌘Z / ⇧⌘Z shortcuts while mounted. */
export function UndoRedo() {
  const qc = useQueryClient();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const refresh = () => void qc.invalidateQueries();
  const undo = useMutation({ mutationFn: api.undo, onSuccess: refresh });
  const redo = useMutation({ mutationFn: api.redo, onSuccess: refresh });
  const w = ws.data;
  const canUndo = !!w?.can_undo && !undo.isPending;
  const canRedo = !!w?.can_redo && !redo.isPending;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "z") return;
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
      e.preventDefault();
      if (e.shiftKey) {
        if (canRedo) redo.mutate();
      } else if (canUndo) undo.mutate();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <>
      <button
        className="btn"
        disabled={!canUndo}
        onClick={() => undo.mutate()}
        title={w?.undo_label ? `Annulla: ${w.undo_label} (⌘Z)` : "Niente da annullare"}
      >
        ↶ Annulla
      </button>
      <button
        className="btn"
        disabled={!canRedo}
        onClick={() => redo.mutate()}
        title={w?.redo_label ? `Ripristina: ${w.redo_label} (⇧⌘Z)` : "Niente da ripristinare"}
      >
        ↷ Ripristina
      </button>
    </>
  );
}

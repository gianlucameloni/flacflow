import { useHistory } from "../hooks/useHistory";

/** Undo/Redo buttons (tooltips show the history label). The ⌘Z / ⇧⌘Z shortcuts live in the layout. */
export function UndoRedo() {
  const h = useHistory();
  const w = h.workspace;
  return (
    <>
      <button
        className="btn"
        disabled={!h.canUndo}
        onClick={h.undo}
        title={w?.undo_label ? `Annulla: ${w.undo_label} (⌘Z)` : "Niente da annullare"}
      >
        ↶ Annulla
      </button>
      <button
        className="btn"
        disabled={!h.canRedo}
        onClick={h.redo}
        title={w?.redo_label ? `Ripristina: ${w.redo_label} (⇧⌘Z)` : "Niente da ripristinare"}
      >
        ↷ Ripristina
      </button>
    </>
  );
}

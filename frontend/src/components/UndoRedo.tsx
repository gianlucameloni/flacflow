import { Redo2, Undo2 } from "lucide-react";
import { useHistory } from "../hooks/useHistory";
import { Button } from "./ui/Button";

/** Annulla modifica / Ripeti buttons (tooltips show the history label). The ⌘Z / ⇧⌘Z shortcuts live in the layout. */
export function UndoRedo() {
  const h = useHistory();
  const w = h.workspace;
  return (
    <>
      <Button
        icon={Undo2}
        disabled={!h.canUndo}
        onClick={h.undo}
        title={w?.undo_label ? `Annulla modifica: ${w.undo_label} (⌘Z)` : "Niente da annullare (⌘Z)"}
      >
        Annulla modifica
      </Button>
      <Button
        icon={Redo2}
        disabled={!h.canRedo}
        onClick={h.redo}
        title={w?.redo_label ? `Ripeti: ${w.redo_label} (⇧⌘Z)` : "Niente da ripetere (⇧⌘Z)"}
      >
        Ripeti
      </Button>
    </>
  );
}

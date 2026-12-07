import { Redo2, Undo2 } from "lucide-react";
import { useHistory } from "../hooks/useHistory";
import { Button } from "./ui/Button";
import { useT } from "../i18n";

/** Annulla modifica / Ripeti buttons (tooltips show the history label). The ⌘Z / ⇧⌘Z shortcuts live in the layout. */
export function UndoRedo() {
  const t = useT();
  const h = useHistory();
  const w = h.workspace;
  return (
    <>
      <Button
        icon={Undo2}
        disabled={!h.canUndo}
        onClick={h.undo}
        title={w?.undo_label ? t("workspace.undoLabel", { label: t.msg(w.undo_label) }) : t("workspace.nothingToUndo")}
      >
        {t("workspace.undo")}
      </Button>
      <Button
        icon={Redo2}
        disabled={!h.canRedo}
        onClick={h.redo}
        title={w?.redo_label ? t("workspace.redoLabel", { label: t.msg(w.redo_label) }) : t("workspace.nothingToRedo")}
      >
        {t("workspace.redo")}
      </Button>
    </>
  );
}

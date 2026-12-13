import { Redo2, Undo2 } from "lucide-react";
import { useHistory } from "../hooks/useHistory";
import { EditTimeline } from "./EditTimeline";
import { Button } from "./ui/Button";
import { useT } from "../i18n";

/** Icon-only while there is nothing to undo / redo (the tooltip says so). Annulla modifica / Ripeti buttons (tooltips show the history label). The ⌘Z / ⇧⌘Z shortcuts live in the layout. */
export function UndoRedo() {
  const t = useT();
  const h = useHistory();
  const w = h.workspace;
  return (
    <>
      <Button
        icon={Undo2}
        iconOnly={!h.canUndo}
        label={t("workspace.undo")}
        disabled={!h.canUndo}
        onClick={h.undo}
        title={w?.undo_label ? t("workspace.undoLabel", { label: t.msg(w.undo_label) }) : t("workspace.nothingToUndo")}
      >
        {t("workspace.undo")}
      </Button>
      <Button
        icon={Redo2}
        iconOnly={!h.canRedo}
        label={t("workspace.redo")}
        disabled={!h.canRedo}
        onClick={h.redo}
        title={w?.redo_label ? t("workspace.redoLabel", { label: t.msg(w.redo_label) }) : t("workspace.nothingToRedo")}
      >
        {t("workspace.redo")}
      </Button>
      {w?.status === "loaded" && w.id !== undefined && <EditTimeline key={w.id} workspaceId={w.id} />}
    </>
  );
}

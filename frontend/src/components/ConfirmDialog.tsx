import type { ReactNode } from "react";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { useT } from "../i18n";

interface Props {
  open: boolean;
  /** a question, e.g. "Eliminare «X»?" */
  title: string;
  message: ReactNode;
  /** explicit verb, e.g. "Elimina 20 file" */
  confirmLabel: string;
  cancelLabel?: string;
  enterPrimary?: boolean;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** Confirmation built on <Dialog>: question title, explicit verb, danger variant focuses the secondary button. */
export function ConfirmDialog({ open, title, message, confirmLabel, cancelLabel, enterPrimary, danger, busy, onConfirm, onCancel }: Props) {
  const t = useT();
  return (
    <Dialog
      open={open}
      onClose={onCancel}
      title={title}
      size="sm"
      busy={busy}
      enterPrimary={enterPrimary}
      destructive={danger}
      footer={
        <>
          <Button onClick={onCancel} disabled={busy}>
            {cancelLabel ?? t("common.cancel")}
          </Button>
          <Button variant={danger ? "danger" : "primary"} onClick={onConfirm} disabled={busy}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-sm text-zinc-600 dark:text-zinc-400">{message}</div>
    </Dialog>
  );
}

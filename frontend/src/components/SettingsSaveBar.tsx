import { useBlocker } from "@tanstack/react-router";
import { Check, Save, Undo2 } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { LeaveProvider, discardAll, hasDirtyForms, saveAll, useDirtyForms } from "../hooks/useUnsaved";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";
import { useT } from "../i18n";

/** «Modifiche non salvate · Annulla modifiche · Salva» sticky at the bottom, plus the leave warning dialog. */
export function SettingsGuard({ children }: { children: ReactNode }) {
  const t = useT();
  const dirty = useDirtyForms();
  const [pending, setPending] = useState<(() => void) | null>(null);
  const [saving, setSaving] = useState(false);
  const blocker = useBlocker({ shouldBlockFn: () => hasDirtyForms(), enableBeforeUnload: () => hasDirtyForms(), withResolver: true });
  const leave = useCallback((go: () => void) => {
    if (hasDirtyForms()) setPending(() => go);
    else go();
  }, []);
  const open = pending !== null || blocker.status === "blocked";
  const stay = () => {
    setPending(null);
    if (blocker.status === "blocked") blocker.reset();
  };
  const proceed = () => {
    const go = pending;
    setPending(null);
    if (go) go();
    else if (blocker.status === "blocked") blocker.proceed();
  };
  const saveBusy = saving || dirty.some((d) => d.saving);
  // the last form was saved while the leave dialog was already up (the save and the next click came in the same moment):
  // nothing is unsaved any more, so the dialog has nothing to ask and the move goes on
  useEffect(() => {
    if (dirty.length > 0 || saving) return;
    if (pending !== null) proceed();
    else if (blocker.status === "blocked") blocker.proceed();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dirty.length, saving, pending, blocker.status]);
  const valid = dirty.every((d) => d.valid);
  const doSave = async () => {
    setSaving(true);
    const ok = await saveAll();
    setSaving(false);
    return ok;
  };
  return (
    <LeaveProvider leave={leave}>
      {children}
      {dirty.length > 0 && (
        <div
          className="sticky bottom-[calc(0.75rem+var(--player-h,0px))] z-20 mt-4 flex flex-wrap items-center gap-3 rounded-panel border border-amber-300 bg-amber-50/95 px-4 py-2 shadow-lg backdrop-blur dark:border-amber-800 dark:bg-amber-950/90"
          role="region"
          aria-label={t("settings.unsavedChanges")}
          data-testid="unsaved-bar"
        >
          <span className="text-sm font-medium text-amber-900 dark:text-amber-200">
            {t("settings.unsavedChanges")}
            <span className="ml-2 font-normal text-amber-800/80 dark:text-amber-300/80">{dirty.map((d) => d.label).join(" · ")}</span>
          </span>
          <span className="ml-auto flex items-center gap-2">
            <Button icon={Undo2} onClick={discardAll} disabled={saveBusy} data-testid="unsaved-discard">
              {t("settings.cancelChanges")}
            </Button>
            <Button variant="primary" icon={saveBusy ? undefined : Save} onClick={() => void doSave()} disabled={saveBusy || !valid} data-testid="unsaved-save" title={valid ? undefined : t("settings.fixTheInvalid")}>
              {saveBusy && <Spinner size={14} />} {t("common.save")}
            </Button>
          </span>
        </div>
      )}
      <Dialog
        open={open}
        onClose={stay}
        title={t("settings.leaveWithoutSaving")}
        size="sm"
        destructive
        busy={saving}
        footer={
          <>
            <Button onClick={stay} disabled={saving}>
              {t("common.cancel")}
            </Button>
            <Button
              variant="danger-ghost"
              onClick={() => {
                discardAll();
                proceed();
              }}
              disabled={saving}
              data-testid="leave-discard"
            >
              {t("common.discardChanges")}
            </Button>
            <Button
              variant="primary"
              disabled={saving || !valid}
              onClick={async () => {
                if (await doSave()) proceed();
              }}
              data-testid="leave-save"
            >
              {t("settings.saveAndContinue")}
            </Button>
          </>
        }
      >
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          {t("settings.unsavedLeaveText", { list: dirty.map((d) => d.label).join(", ") || t("settings.settingsWord") })}
        </p>
      </Dialog>
    </LeaveProvider>
  );
}

/** Ephemeral «Salvato» indicator for fields that save on their own. */
export function useSavedFlash(): [boolean, () => void] {
  const [on, setOn] = useState(false);
  const t = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(t.current), []);
  return [
    on,
    () => {
      setOn(true);
      window.clearTimeout(t.current);
      t.current = window.setTimeout(() => setOn(false), 2000);
    },
  ];
}

export function SavedMark({ show }: { show: boolean }) {
  const t = useT();
  return (
    <span className={`inline-flex items-center gap-1 text-xs text-green-700 transition-opacity dark:text-green-400 ${show ? "opacity-100" : "opacity-0"}`} role="status" aria-live="polite">
      {show && (
        <>
          <Check size={12} aria-hidden /> {t("settings.saved")}
        </>
      )}
    </span>
  );
}

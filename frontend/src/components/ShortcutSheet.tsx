import { Keyboard } from "lucide-react";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { hasKey, useT, type MessageKey } from "../i18n";

/** Dispatched on window to open the sheet from a menu (Layout listens). */
export const SHORTCUTS_EVENT = "flacflow:shortcuts";

interface Group {
  title: MessageKey;
  /** [key combination (symbols stay as they are, words come from the catalog), description] */
  rows: [keys: MessageKey | string, what: MessageKey][];
}

export const SHORTCUT_GROUPS: Group[] = [
  {
    title: "shortcuts.general",
    rows: [
      ["?", "shortcuts.openList"],
      ["⌘K", "commands.title"],
      ["⌘Z", "shortcuts.undo"],
      ["⇧⌘Z", "shortcuts.redo"],
      ["Esc", "shortcuts.escape"],
      ["shortcuts.keySpace", "shortcuts.playPause"],
      ["/", "shortcuts.filter"],
      ["E", "shortcuts.editPanel"],
    ],
  },
  {
    title: "shortcuts.selection",
    rows: [
      ["shortcuts.keyClick", "shortcuts.selectRow"],
      ["shortcuts.keyShiftClick", "shortcuts.selectRange"],
      ["shortcuts.keyCmdClick", "shortcuts.toggleRow"],
      ["⌘A", "shortcuts.selectAll"],
      ["↑ ↓ ← →", "shortcuts.moveCell"],
    ],
  },
  {
    title: "shortcuts.editing",
    rows: [
      ["shortcuts.keyDoubleClick", "shortcuts.editCell"],
      ["shortcuts.keyTab", "shortcuts.confirmNext"],
      ["shortcuts.keyType", "shortcuts.startTyping"],
      ["⌘C · ⌘V", "shortcuts.copyPaste"],
      ["shortcuts.keyDelete", "shortcuts.removeTag"],
      ["shortcuts.keyCmdEnter", "shortcuts.saveMulti"],
      ["shortcuts.keyDoubleClickAnalysis", "shortcuts.openSpectrogram"],
      ["shortcuts.keyRightClick", "shortcuts.rowMenu"],
    ],
  },
];

export function ShortcutSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT();
  return (
    <Dialog open={open} onClose={onClose} title={t("common.keyboardShortcuts")} size="md" footer={<Button onClick={onClose}>{t("common.close")}</Button>} testId="shortcut-sheet">
      <div className="space-y-4">
        {SHORTCUT_GROUPS.map((g) => (
          <section key={g.title}>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t(g.title)}</h3>
            <dl className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">
              {g.rows.map(([keys, what]) => (
                <div key={keys} className="flex items-center justify-between gap-4 py-1.5">
                  <dd className="order-2 text-zinc-600 dark:text-zinc-400">{t(what)}</dd>
                  <dt className="order-1 shrink-0">
                    <kbd className="rounded-chip border border-zinc-300 bg-zinc-50 px-1.5 py-0.5 font-sans text-xs dark:border-zinc-700 dark:bg-zinc-800">{hasKey(keys) ? t(keys) : keys}</kbd>
                  </dt>
                </div>
              ))}
            </dl>
          </section>
        ))}
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("common.multipleValuesAre")}</p>
      </div>
    </Dialog>
  );
}

export function ShortcutButton({ onClick }: { onClick: () => void }) {
  const t = useT();
  return (
    <Button variant="ghost" icon={Keyboard} iconOnly label={t("common.keyboardShortcuts2")} onClick={onClick} data-testid="shortcuts-button" />
  );
}

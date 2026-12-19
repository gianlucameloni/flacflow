import { useState } from "react";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { EMPTY_LAYOUT, type GridLayout, type GridMode } from "../grid/layout";
import { Button } from "./ui/Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { Dialog } from "./ui/Dialog";

interface SavedLayout {
  name: string;
  layout: GridLayout;
}

const NO_SAVED_LAYOUTS = { active: null, saved: [] } satisfies { active: string | null; saved: SavedLayout[] };

export function useGridLayouts(mode: GridMode) {
  const [working, setWorking] = usePersistentState<GridLayout>(`flacflow.grid.layout.${mode}`, EMPTY_LAYOUT);
  const [state, setState] = usePersistentState<{ active: string | null; saved: SavedLayout[] }>(
    `flacflow.grid.layouts.${mode}`, NO_SAVED_LAYOUTS,
  );
  const applied = state.saved.find(({ name }) => name === state.active);
  const layout = applied?.layout ?? working;

  return {
    active: applied?.name ?? null,
    layout,
    saved: state.saved,
    edit(next: GridLayout) {
      if (!applied) {
        setWorking(next);
        return;
      }
      setState({ ...state, saved: state.saved.map((item) => item.name === applied.name ? { ...item, layout: next } : item) });
    },
    save(name: string) {
      setState({ active: name, saved: [...state.saved, { name, layout }] });
    },
    apply(name: string | null) {
      setState({ ...state, active: name });
    },
    remove(name: string) {
      setState({
        active: state.active === name ? null : state.active,
        saved: state.saved.filter((item) => item.name !== name),
      });
    },
  };
}

export function GridLayouts({ open, onClose, layouts }: {
  open: boolean;
  onClose: () => void;
  layouts: ReturnType<typeof useGridLayouts>;
}) {
  const t = useT();
  const [name, setName] = useState("");
  const [remove, setRemove] = useState<string | null>(null);
  const trimmed = name.trim();
  const duplicate = layouts.saved.some((item) => item.name.toLowerCase() === trimmed.toLowerCase());
  const close = () => {
    setName("");
    onClose();
  };

  return (
    <>
      <Dialog
        open={open}
        title={t("gridLayouts.title")}
        onClose={close}
        footer={<Button onClick={close}>{t("common.close")}</Button>}
        testId="grid-layouts"
      >
        <form className="space-y-2" onSubmit={(e) => {
          e.preventDefault();
          if (!trimmed || duplicate) return;
          layouts.save(trimmed);
          setName("");
        }}>
          <label className="block text-sm font-medium" htmlFor="grid-layout-name">{t("gridLayouts.name")}</label>
          <div className="flex items-center gap-2">
            <input id="grid-layout-name" className="input min-w-0 flex-1" maxLength={60} value={name}
              onChange={(e) => setName(e.currentTarget.value)} />
            <Button type="submit" disabled={!trimmed || duplicate}>{t("gridLayouts.save")}</Button>
          </div>
          {duplicate && <p role="status" className="text-sm text-amber-700 dark:text-amber-300">{t("gridLayouts.duplicate")}</p>}
        </form>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("gridLayouts.autoSave")}</p>
        <ul className="divide-y divide-zinc-200 dark:divide-zinc-700">
          {[{ name: null }, ...layouts.saved].map(({ name }) => {
            const active = name === layouts.active;
            const label = name ?? t("gridLayouts.working");
            return (
              <li key={name === null ? "" : name} className="flex items-center gap-2 py-2 text-sm">
                <span className="min-w-0 flex-1 break-words">{label}</span>
                {active ? <span className="text-zinc-500 dark:text-zinc-400">{t("gridLayouts.active")}</span> : (
                  <Button size="sm" aria-label={t("gridLayouts.applyNamed", { name: label })} onClick={() => layouts.apply(name)}>{t("common.apply")}</Button>
                )}
                {name !== null && (
                  <Button size="sm" variant="danger-ghost" aria-label={t("gridLayouts.removeNamed", { name })} onClick={() => setRemove(name)}>{t("common.remove")}</Button>
                )}
              </li>
            );
          })}
        </ul>
      </Dialog>
      <ConfirmDialog
        open={remove !== null}
        title={t("gridLayouts.removeNamed", { name: remove ?? "" })}
        message={t("gridLayouts.removeHelp")}
        confirmLabel={t("common.remove")}
        danger
        onCancel={() => setRemove(null)}
        onConfirm={() => {
          if (remove !== null) layouts.remove(remove);
          setRemove(null);
        }}
      />
    </>
  );
}

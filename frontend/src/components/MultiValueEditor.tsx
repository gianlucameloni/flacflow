import { Plus, X } from "lucide-react";
import { useState } from "react";
import { type Anchor, Popover } from "./Popover";
import { Button } from "./ui/Button";
import { useT } from "../i18n";

/**
 * List editor for multi-value tags: one input per value, so a value that legitimately contains
 * "; " round-trips untouched (the text form splits on "; ").
 */
export function MultiValueEditor({
  anchor,
  initial,
  title,
  onSave,
  onCancel,
}: {
  anchor: Anchor;
  initial: string[];
  title: string;
  onSave: (values: string[]) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const [values, setValues] = useState<string[]>(initial.length ? initial : [""]);
  const set = (i: number, v: string) => setValues(values.map((x, j) => (j === i ? v : x)));
  const save = () => onSave(values.map((v) => v.trim()).filter((v) => v !== ""));
  return (
    <Popover role="dialog" anchor={anchor} onClose={onCancel} className="w-80 p-3" label={t("workspace.multipleValuesEditor")}>
      <div
        data-testid="multi-editor"
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            save();
          }
        }}
      >
        <div className="mb-2 text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{title}</div>
        <div className="space-y-1.5">
          {values.map((v, i) => (
            <div key={i} className="flex gap-1">
              <input
                autoFocus={i === values.length - 1 && i > 0}
                className="input min-w-0 flex-1"
                value={v}
                onChange={(e) => set(i, e.target.value)}
                aria-label={t("workspace.valueN", { n: i + 1 })}
              />
              <Button
                variant="ghost"
                size="sm"
                iconOnly
                icon={X}
                className="btn-remove"
                onClick={() => setValues(values.filter((_, j) => j !== i))}
                label={t("workspace.removeValue")}
              />
            </div>
          ))}
        </div>
        <button className="link mt-2 inline-flex items-center gap-1 text-xs" onClick={() => setValues([...values, ""])}>
          <Plus size={12} aria-hidden /> {t("workspace.addValue")}
        </button>
        <p className="mt-2 text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.noValueThe")}</p>
        <div className="mt-2 flex justify-end gap-2">
          <Button onClick={onCancel}>{t("common.cancel")}</Button>
          <Button variant="primary" onClick={save}>
            {t("common.save")}
          </Button>
        </div>
      </div>
    </Popover>
  );
}

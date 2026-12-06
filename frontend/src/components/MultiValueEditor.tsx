import { useState } from "react";
import { type Anchor, Popover } from "./Popover";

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
  const [values, setValues] = useState<string[]>(initial.length ? initial : [""]);
  const set = (i: number, v: string) => setValues(values.map((x, j) => (j === i ? v : x)));
  const save = () => onSave(values.map((v) => v.trim()).filter((v) => v !== ""));
  return (
    <Popover anchor={anchor} onClose={onCancel} className="w-80 p-3" label="Editor valori multipli">
      <div
        data-testid="multi-editor"
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            save();
          }
        }}
      >
        <div className="mb-2 text-xs font-medium uppercase tracking-wide text-zinc-500">{title}</div>
        <div className="space-y-1.5">
          {values.map((v, i) => (
            <div key={i} className="flex gap-1">
              <input
                autoFocus={i === values.length - 1 && i > 0}
                className="min-w-0 flex-1 rounded border border-zinc-300 bg-white px-2 py-1 dark:border-zinc-600 dark:bg-zinc-950"
                value={v}
                onChange={(e) => set(i, e.target.value)}
                aria-label={`Valore ${i + 1}`}
              />
              <button
                className="rounded px-2 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"
                onClick={() => setValues(values.filter((_, j) => j !== i))}
                aria-label="Rimuovi valore"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
        <button className="mt-2 text-xs text-indigo-600 hover:underline" onClick={() => setValues([...values, ""])}>
          + valore
        </button>
        <p className="mt-2 text-xs text-zinc-500">Nessun valore = il tag viene rimosso. ⌘Invio per salvare.</p>
        <div className="mt-2 flex justify-end gap-2">
          <button className="btn" onClick={onCancel}>
            Annulla
          </button>
          <button className="btn btn-primary" onClick={save}>
            Salva
          </button>
        </div>
      </div>
    </Popover>
  );
}

import { useState } from "react";
import type { RuleField } from "../api/types";

/** Best-effort client-side check of a Python regex (named groups / inline flags translated). */
export function regexError(src: string): string | null {
  if (src === "") return null;
  const js = src
    .replace(/^\(\?[aiLmsux]+\)/, "")
    .replace(/\(\?P</g, "(?<")
    .replace(/\(\?P=(\w+)\)/g, "\\k<$1>");
  try {
    new RegExp(js);
    return null;
  } catch (e) {
    return (e as Error).message.replace(/^Invalid regular expression: /, "");
  }
}

const inputCls =
  "w-full rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-950";

function ListEditor({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [asText, setAsText] = useState(false);
  if (asText) {
    return (
      <div className="space-y-1">
        <textarea
          className={`${inputCls} font-mono`}
          rows={Math.min(12, Math.max(3, value.length + 1))}
          value={value.join("\n")}
          onChange={(e) => onChange(e.target.value === "" ? [] : e.target.value.split("\n"))}
          spellCheck={false}
        />
        <button className="text-xs text-indigo-700 underline dark:text-indigo-300" onClick={() => setAsText(false)}>
          Modifica come elenco
        </button>
      </div>
    );
  }
  return (
    <div className="space-y-1">
      {value.map((v, i) => (
        <div key={i} className="flex gap-1">
          <input
            className={`${inputCls} font-mono`}
            value={v}
            spellCheck={false}
            onChange={(e) => onChange(value.map((x, j) => (j === i ? e.target.value : x)))}
          />
          <button className="btn !px-2" title="Rimuovi" onClick={() => onChange(value.filter((_, j) => j !== i))}>
            ✕
          </button>
        </div>
      ))}
      <div className="flex gap-3">
        <button className="btn !py-0.5" onClick={() => onChange([...value, ""])}>
          + Aggiungi
        </button>
        <button className="text-xs text-indigo-700 underline dark:text-indigo-300" onClick={() => setAsText(true)}>
          Modifica come testo (uno per riga)
        </button>
      </div>
    </div>
  );
}

function FieldInput({ f, value, onChange }: { f: RuleField; value: unknown; onChange: (v: unknown) => void }) {
  switch (f.kind) {
    case "bool":
      return <input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />;
    case "enum":
      return (
        <select className={inputCls} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
          {(f.options ?? []).map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      );
    case "list[string]":
      return <ListEditor value={(value as string[]) ?? []} onChange={onChange} />;
    case "regex": {
      const v = String(value ?? "");
      const err = regexError(v);
      return (
        <div>
          <input
            className={`${inputCls} font-mono ${err ? "!border-red-500" : ""}`}
            value={v}
            spellCheck={false}
            onChange={(e) => onChange(e.target.value)}
          />
          {err && <p className="mt-0.5 text-xs text-red-600">Regex non valida: {err}</p>}
        </div>
      );
    }
    case "template":
      return (
        <input
          className={`${inputCls} font-mono`}
          value={String(value ?? "")}
          spellCheck={false}
          onChange={(e) => onChange(e.target.value)}
        />
      );
    default:
      return <input className={inputCls} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
}

/** Generic form generated from a rule type's parameter schema. */
export function RuleForm({
  fields,
  params,
  onChange,
}: {
  fields: RuleField[];
  params: Record<string, unknown>;
  onChange: (p: Record<string, unknown>) => void;
}) {
  if (fields.length === 0) return <p className="text-sm text-zinc-500">Nessun parametro.</p>;
  return (
    <div className="space-y-3">
      {fields.map((f) => (
        <div key={f.name}>
          <label className="mb-0.5 block text-sm font-medium">{f.label}</label>
          <FieldInput f={f} value={params[f.name] ?? f.default} onChange={(v) => onChange({ ...params, [f.name]: v })} />
          {f.help && <p className="mt-0.5 text-xs text-zinc-500">{f.help}</p>}
        </div>
      ))}
    </div>
  );
}

export function defaultParams(fields: RuleField[]): Record<string, unknown> {
  return Object.fromEntries(fields.map((f) => [f.name, f.default]));
}

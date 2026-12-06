import { Plus, Wand2, X } from "lucide-react";
import { useState } from "react";
import type { RuleField } from "../api/types";
import { PatternBuilder } from "./PatternBuilder";
import { Button } from "./ui/Button";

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


function ListEditor({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [asText, setAsText] = useState(false);
  if (asText) {
    return (
      <div className="space-y-1">
        <textarea
          className={`input font-mono`}
          aria-label="Elenco, uno per riga"
          rows={Math.min(12, Math.max(3, value.length + 1))}
          value={value.join("\n")}
          onChange={(e) => onChange(e.target.value === "" ? [] : e.target.value.split("\n"))}
          spellCheck={false}
        />
        <button className="link text-xs underline" onClick={() => setAsText(false)}>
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
            className={`input font-mono`}
            aria-label={`Valore ${i + 1}`}
            value={v}
            spellCheck={false}
            onChange={(e) => onChange(value.map((x, j) => (j === i ? e.target.value : x)))}
          />
          <Button iconOnly icon={X} className="btn-remove" label="Rimuovi" onClick={() => onChange(value.filter((_, j) => j !== i))} />
        </div>
      ))}
      <div className="flex gap-3">
        <Button size="sm" icon={Plus} onClick={() => onChange([...value, ""])}>
          Aggiungi
        </Button>
        <button className="link text-xs underline" onClick={() => setAsText(true)}>
          Modifica come testo (uno per riga)
        </button>
      </div>
    </div>
  );
}

function FieldInput({ f, value, onChange, label }: { f: RuleField; value: unknown; onChange: (v: unknown) => void; label: string }) {
  switch (f.kind) {
    case "bool":
      return <input type="checkbox" checked={Boolean(value)} aria-label={label} onChange={(e) => onChange(e.target.checked)} />;
    case "enum":
      return (
        <select className="select" aria-label={label} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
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
            className={`input font-mono ${err ? "!border-red-500" : ""}`}
            aria-label={label}
            value={v}
            spellCheck={false}
            onChange={(e) => onChange(e.target.value)}
          />
          {err && <p className="mt-0.5 text-xs text-red-700 dark:text-red-400">Regex non valida: {err}</p>}
        </div>
      );
    }
    case "template":
      return (
        <input
          className={`input font-mono`}
          aria-label={label}
          value={String(value ?? "")}
          spellCheck={false}
          onChange={(e) => onChange(e.target.value)}
        />
      );
    default:
      return <input className="input" aria-label={label} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
}

/** Generic form generated from a rule type's parameter schema. */
export function RuleForm({
  fields,
  params,
  onChange,
  ruleType,
}: {
  fields: RuleField[];
  params: Record<string, unknown>;
  onChange: (p: Record<string, unknown>) => void;
  ruleType?: string;
}) {
  const [builder, setBuilder] = useState(false);
  if (fields.length === 0) return <p className="text-sm text-zinc-500 dark:text-zinc-400">Nessun parametro.</p>;
  return (
    <div className="space-y-3">
      {fields.map((f) => (
        <div key={f.name}>
          <div className="mb-0.5 text-xs font-medium text-zinc-700 dark:text-zinc-300">{f.label}</div>
          <FieldInput f={f} value={params[f.name] ?? f.default} onChange={(v) => onChange({ ...params, [f.name]: v })} label={f.label} />
          {f.help && <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">{f.help}</p>}
          {ruleType === "tag_from_path" && f.name === "pattern" && (
            <Button size="sm" icon={Wand2} className="mt-1.5" onClick={() => setBuilder(true)} data-testid="open-pattern-builder">
              Costruisci dal nome file
            </Button>
          )}
        </div>
      ))}
      {ruleType === "tag_from_path" && (
        <PatternBuilder
          open={builder}
          onClose={() => setBuilder(false)}
          source={String(params.source ?? "filename")}
          onUse={(rx) => {
            onChange({ ...params, pattern: rx });
            setBuilder(false);
          }}
        />
      )}
    </div>
  );
}

export function defaultParams(fields: RuleField[]): Record<string, unknown> {
  return Object.fromEntries(fields.map((f) => [f.name, f.default]));
}

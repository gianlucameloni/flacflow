import { Plus, Wand2, X } from "lucide-react";
import { useState } from "react";
import type { RuleField } from "../api/types";
import { StripPatternsEditor } from "./StripPatternsEditor";
import { PatternBuilder } from "./PatternBuilder";
import { EffectiveSchemaList, followsSchema, useEffectiveParams } from "./SchemaRuleView";
import { Button } from "./ui/Button";
import { ruleFieldHelp, ruleFieldLabel, ruleOptionLabel } from "../lib";
import { useT } from "../i18n";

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
  const t = useT();
  const [asText, setAsText] = useState(false);
  if (asText) {
    return (
      <div className="space-y-1">
        <textarea
          className={`input font-mono`}
          aria-label={t("settings.listOnePer")}
          rows={Math.min(12, Math.max(3, value.length + 1))}
          value={value.join("\n")}
          onChange={(e) => onChange(e.target.value === "" ? [] : e.target.value.split("\n"))}
          spellCheck={false}
        />
        <button className="link text-xs underline" onClick={() => setAsText(false)}>
          {t("settings.editAsList")}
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
            aria-label={t("workspace.valueN", { n: i + 1 })}
            value={v}
            spellCheck={false}
            onChange={(e) => onChange(value.map((x, j) => (j === i ? e.target.value : x)))}
          />
          <Button iconOnly icon={X} className="btn-remove" label={t("common.remove")} onClick={() => onChange(value.filter((_, j) => j !== i))} />
        </div>
      ))}
      <div className="flex gap-3">
        <Button size="sm" icon={Plus} onClick={() => onChange([...value, ""])}>
          {t("common.add")}
        </Button>
        <button className="link text-xs underline" onClick={() => setAsText(true)}>
          {t("settings.editAsText")}
        </button>
      </div>
    </div>
  );
}

function FieldInput({ f, value, onChange, label, ruleType }: { f: RuleField; value: unknown; onChange: (v: unknown) => void; label: string; ruleType?: string }) {
  const t = useT();
  switch (f.kind) {
    case "bool":
      return <input type="checkbox" checked={Boolean(value)} aria-label={label} onChange={(e) => onChange(e.target.checked)} />;
    case "enum":
      return (
        <select className="select" aria-label={label} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
          {(f.options ?? []).map((o) => (
            <option key={o.value} value={o.value}>
              {ruleOptionLabel(ruleType, f.name, o)}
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
          {err && <p className="mt-0.5 text-xs text-red-700 dark:text-red-400">{t("settings.invalidRegex", { err })}</p>}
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
  const t = useT();
  const [builder, setBuilder] = useState(false);
  if (fields.length === 0) return <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.noParameters")}</p>;
  // a rule that follows the tag schema ignores its own lists: they are replaced by the effective, read-only list
  const follows = followsSchema(ruleType, params);
  const effective = useEffectiveParams(ruleType);
  if (ruleType === "strip_patterns") return <StripPatternsEditor params={params} onChange={onChange} />;
  const hidden = follows ? (ruleType === "check_required" ? ["tags", "recommended"] : ["tags"]) : [];
  return (
    <div className="space-y-3">
      {fields.filter((f) => !hidden.includes(f.name)).map((f) => (
        <div key={f.name}>
          <div className="mb-0.5 text-xs font-medium text-zinc-700 dark:text-zinc-300">{ruleFieldLabel(ruleType, f)}</div>
          <FieldInput f={f} value={params[f.name] ?? f.default} onChange={(v) =>
              // switching the schema off keeps today's effective list as the manual one, so no tag is lost by accident; switching it on leaves the list as is (ignored)
              onChange({ ...params, [f.name]: v, ...(f.name === "from_schema" && v === false && follows && effective ? effective : {}) })
            } label={ruleFieldLabel(ruleType, f)} ruleType={ruleType} />
          {f.help && <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">{ruleFieldHelp(ruleType, f)}</p>}
          {follows && f.name === "from_schema" && ruleType && <div className="mt-2"><EffectiveSchemaList ruleType={ruleType} /></div>}
          {ruleType === "tag_from_path" && f.name === "pattern" && (
            <Button size="sm" icon={Wand2} className="mt-1.5" onClick={() => setBuilder(true)} data-testid="open-pattern-builder">
              {t("settings.buildFromThe")}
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

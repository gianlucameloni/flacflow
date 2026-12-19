import { Plus, X } from "lucide-react";
import { useState } from "react";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

type Params = Record<string, unknown>;
const standard = ["TITLE", "ALBUM"];
const has = (tags: string[], tag: string) => tags.some(value => value.toUpperCase() === tag);
const toggle = (tags: string[], tag: string, checked: boolean) =>
  checked ? (has(tags, tag) ? tags : [...tags, tag]) : tags.filter(value => value.toUpperCase() !== tag);
const same = (a: string[], b: string[]) => a.length === b.length && a.every(tag => has(b, tag.toUpperCase()));

export function StripPatternsEditor({ params, onChange }: { params: Params; onChange: (p: Params) => void }) {
  const t = useT();
  const [custom, setCustom] = useState("");
  const [asText, setAsText] = useState(false);
  const patterns = (params.patterns ?? []) as string[];
  const defaults = (params.tags ?? ["TITLE"]) as string[];
  const targets = params.pattern_tags as string[][] | undefined;
  const rows = targets?.length ? targets : patterns.map(() => defaults);
  const columns = [...new Set([...standard, ...defaults, ...rows.flat()].map(tag => tag.toUpperCase()))];
  const tagName = custom.trim().toUpperCase();
  const canAdd = !!tagName && !columns.includes(tagName);
  const update = (values: string[], selections: string[][], tags = defaults) => {
    const next: Params = { ...params, patterns: values, tags };
    if (selections.every(row => same(row, tags))) delete next.pattern_tags;
    else next.pattern_tags = selections;
    onChange(next);
  };
  const setColumn = (tag: string, checked: boolean) =>
    update(patterns, rows.map(row => toggle(row, tag, checked)), toggle(defaults, tag, checked));
  const uniform = rows.every(row => same(row, rows[0]!));

  return (
    <div className="min-w-0 space-y-3" data-testid="strip-patterns">
      <p className="text-xs">{t("settings.stripHelp")}</p>
      {asText && uniform ? (
        <textarea className="input font-mono" aria-label={t("settings.listOnePer")} spellCheck={false}
          rows={Math.min(12, Math.max(3, patterns.length + 1))} value={patterns.join("\n")}
          onChange={event => {
            const values = event.target.value ? event.target.value.split("\n") : [];
            const tags = rows[0] ?? defaults;
            update(values, values.map(() => tags), tags);
          }} />
      ) : (
        <div className="-mx-1 overflow-x-auto px-1">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-zinc-200 dark:border-zinc-700">
                <th scope="col" className="w-full text-left">{t("rule.strip_patterns.patterns.label")}</th>
                {columns.map(tag => {
                  const count = rows.filter(row => has(row, tag)).length;
                  return (
                    <th key={tag} scope="col" className="whitespace-nowrap px-2 py-2">
                      <label className="flex cursor-pointer flex-col items-center gap-1">
                        <span>{tag}</span>
                        <input type="checkbox" aria-label={t("settings.stripAll", { tag })}
                          ref={el => { if (el) el.indeterminate = count > 0 && count < rows.length; }}
                          checked={rows.length ? count === rows.length : has(defaults, tag)}
                          onChange={event => setColumn(tag, event.target.checked)} />
                      </label>
                    </th>
                  );
                })}
                <th scope="col"><span className="sr-only">{t("common.remove")}</span></th>
              </tr>
            </thead>
            <tbody>
              {patterns.map((pattern, i) => (
                <tr key={i}>
                  <td className="min-w-36 py-1">
                    <input className="input font-mono" spellCheck={false} aria-label={t("workspace.valueN", { n: i + 1 })}
                      value={pattern} onChange={event => update(patterns.with(i, event.target.value), rows)} />
                  </td>
                  {columns.map(tag => (
                    <td key={tag} className="text-center">
                      <label className="block cursor-pointer p-2">
                        <input type="checkbox" aria-label={t("settings.stripRow", { n: i + 1, tag })}
                          checked={has(rows[i]!, tag)}
                          onChange={event => update(patterns, rows.with(i, toggle(rows[i]!, tag, event.target.checked)))} />
                      </label>
                    </td>
                  ))}
                  <td>
                    <Button iconOnly icon={X} className="btn-remove" label={t("common.remove")}
                      onClick={() => update(patterns.filter((_, j) => i !== j), rows.filter((_, j) => i !== j))} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        {!asText && <Button size="sm" icon={Plus} onClick={() => update([...patterns, ""], [...rows, defaults])}>{t("common.add")}</Button>}
        {uniform && <button className="link text-xs underline" onClick={() => setAsText(!asText)}>
          {t(asText ? "settings.editAsList" : "settings.editAsText")}
        </button>}
      </div>
      {!asText && <div className="flex flex-wrap items-center gap-2">
        <input className="input w-36 font-mono" aria-label={t("settings.stripCustom")} placeholder={t("settings.stripCustom")}
          value={custom} onChange={event => setCustom(event.target.value)} />
        <Button size="sm" disabled={!canAdd} onClick={() => { setColumn(tagName, true); setCustom(""); }}>
          {t("settings.stripAddAll")}
        </Button>
      </div>}
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("rule.strip_patterns.patterns.help")}</p>
    </div>
  );
}

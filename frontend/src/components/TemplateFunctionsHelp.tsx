import { useT } from "../i18n";
import type { MessageKey } from "../i18n";

// i18n-ignore (template syntax)
const ROWS: [examples: string[], what: MessageKey][] = [
  [["{artist|upper}", "{artist|lower}", "{album|title}"], "templateFn.case"],
  [["{artist|left:1}", "{album|right:4}"], "templateFn.cut"],
  [["{title|replace:old:new}"], "templateFn.replace"],
  [["{title|regex:\\s*\\(.*\\)$:}"], "templateFn.regex"],
  [["{track|pad:3}"], "templateFn.pad"],
  [["{artist|initial}"], "templateFn.initial"],
  [["{genre|first}"], "templateFn.first"],
  [["{artist|default:Unknown}"], "templateFn.default"],
];

/** Compact list of the template functions (DESIGN 17.4), collapsed so it stays out of the way. */
export function TemplateFunctionsHelp() {
  const t = useT();
  return (
    <details className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="template-functions-help">
      <summary className="cursor-pointer select-none">{t("templateFn.title")}</summary>
      <div className="mt-1 space-y-1">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
          {ROWS.map(([examples, what]) => (
            <div key={what} className="contents">
              <dt className="font-mono text-zinc-700 dark:text-zinc-300">{examples.join("  ")}</dt>
              <dd>{t(what)}</dd>
            </div>
          ))}
        </dl>
        <p>
          {t.rich("templateFn.intro", {
            chain: <code>{"{artist|initial|upper}"}</code>,
            esc: <code>{": | } ?"}</code>,
            tag: <code>{"{tag:name}"}</code>,
          })}
        </p>
      </div>
    </details>
  );
}

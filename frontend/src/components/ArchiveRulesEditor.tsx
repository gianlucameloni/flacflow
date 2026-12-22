import { Folder, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import type { ArchiveRule } from "../api/types";
import { repeatsSegment } from "../archivePaths";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { SourceFolderPicker } from "./SourceFolderPicker";
import { KeepFromSelect } from "./KeepFromSelect";
import { useT } from "../i18n";

/** The rules as edited (no server-side error field). */
export type RuleDraft = Pick<ArchiveRule, "source" | "destination" | "keep_from">;

export const emptyRule = (destination = ""): RuleDraft => ({ source: "", destination, keep_from: "rule_folder" });

/** List editor for the archive rules (DESIGN 18.6): source folder (picked in the source), archive folder
 * (picked inside the archive roots) and how much of the path is kept. */
export function ArchiveRulesEditor({
  rules,
  stored,
  onChange,
  defaultDestination,
}: {
  rules: RuleDraft[];
  /** the saved rules, to show why one of them stopped being usable */
  stored: ArchiveRule[];
  onChange: (rules: RuleDraft[]) => void;
  /** where a new rule's destination starts (the archive folder, or the only archive root) */
  defaultDestination: string;
}) {
  const t = useT();
  const [pickSource, setPickSource] = useState<number | null>(null);
  const [pickDest, setPickDest] = useState<number | null>(null);
  const set = (i: number, patch: Partial<RuleDraft>) => onChange(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="space-y-2" data-testid="archive-rules">
      <h3 className="text-sm font-semibold">{t("settings.archiveRules")}</h3>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.archiveRulesHelp")}</p>
      <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("settings.archiveRulesDefault")}</p>
      {rules.length === 0 && <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.archiveNoRules")}</p>}
      <ul className="space-y-2">
        {rules.map((r, i) => {
          const saved = stored.find((s) => s.source === r.source && s.destination === r.destination);
          return (
            <li key={i} className="space-y-2 rounded-(--radius-control) border border-zinc-200 p-3 dark:border-zinc-700" data-testid="archive-rule">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium">{t("settings.archiveRuleN", { n: i + 1 })}</span>
                <Button size="sm" variant="danger-ghost" icon={Trash2} onClick={() => onChange(rules.filter((_, j) => j !== i))} data-testid="archive-rule-remove">
                  {t("settings.archiveRuleRemove")}
                </Button>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <Field label={t("settings.archiveRuleSource")} hint={t("settings.archiveRuleSourceHint")}>
                  <div className="flex gap-2">
                    <input
                      className="input font-mono"
                      spellCheck={false}
                      value={r.source}
                      aria-label={t("settings.archiveRuleSource")}
                      data-testid="archive-rule-source"
                      onChange={(e) => set(i, { source: e.target.value })}
                    />
                    <Button className="whitespace-nowrap" icon={Folder} onClick={() => setPickSource(i)} data-testid="archive-rule-pick-source">
                      {t("common.browse")}
                    </Button>
                  </div>
                </Field>
                <Field label={t("settings.archiveRuleDestination")}>
                  <div className="flex gap-2">
                    <input
                      className="input font-mono"
                      spellCheck={false}
                      value={r.destination}
                      aria-label={t("settings.archiveRuleDestination")}
                      data-testid="archive-rule-destination"
                      onChange={(e) => set(i, { destination: e.target.value })}
                    />
                    <Button className="whitespace-nowrap" icon={Folder} onClick={() => setPickDest(i)} data-testid="archive-rule-pick-destination">
                      {t("common.browse")}
                    </Button>
                  </div>
                </Field>
              </div>
              <Field label={t("settings.archiveRuleKeep")}>
                <KeepFromSelect
                  value={r.keep_from}
                  onChange={(v) => set(i, { keep_from: v })}
                  ruleSource={r.source}
                  destination={r.destination || defaultDestination}
                  testId="archive-rule-keep"
                  exampleTestId="archive-rule-example"
                  label={t("settings.archiveRuleKeep")}
                />
              </Field>
              {r.keep_from === "source_root" && repeatsSegment(r.destination, r.source) && (
                <p className="text-xs text-amber-700 dark:text-amber-400" data-testid="archive-rule-duplicate">
                  {t("archive.duplicateSegment", { segment: repeatsSegment(r.destination, r.source)! })}{" "}
                  <button className="link" onClick={() => set(i, { keep_from: "rule_folder" })} data-testid="archive-rule-use-rule-folder">
                    {t("archive.useRuleFolder")}
                  </button>
                </p>
              )}
              {saved?.error != null && <p className="text-xs text-red-700 dark:text-red-400">{t.msg(saved.error)}</p>}
            </li>
          );
        })}
      </ul>
      <Button icon={Plus} onClick={() => onChange([...rules, emptyRule(defaultDestination)])} data-testid="archive-rule-add">
        {t("settings.archiveRuleAdd")}
      </Button>
      <SourceFolderPicker
        open={pickSource !== null}
        initial={pickSource !== null ? (rules[pickSource]?.source ?? "") : ""}
        title={t("settings.pickSourceFolder")}
        onCancel={() => setPickSource(null)}
        onPick={(p) => {
          if (pickSource !== null) set(pickSource, { source: p });
          setPickSource(null);
        }}
      />
      <ExportFolderPicker
        open={pickDest !== null}
        kind="archive"
        initial={pickDest !== null ? (rules[pickDest]?.destination || defaultDestination) : ""}
        title={t("settings.archiveRuleDestination")}
        onCancel={() => setPickDest(null)}
        onPick={(p) => {
          if (pickDest !== null) set(pickDest, { destination: p });
          setPickDest(null);
        }}
      />
    </div>
  );
}

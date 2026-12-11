import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, FlaskConical, GripVertical, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { RuleDef, RuleTypeInfo } from "../api/types";
import { ConfirmDialog } from "./ConfirmDialog";
import { RuleForm } from "./RuleForm";
import { SchemaSummary } from "./SchemaRuleView";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { ruleTypeDescription, ruleTypeLabel } from "../lib";
import { useFormGuard } from "../hooks/useUnsaved";
import { useT } from "../i18n";

interface Props {
  rule: RuleDef;
  info: RuleTypeInfo | undefined;
  onTest: (params: Record<string, unknown>) => void;
  testing: boolean;
  /** why «Test» cannot be pressed (no album chosen / no workspace): shown as its tooltip and under the card title */
  testHint?: string;
}

/** One pipeline step: drag handle, enable switch, generic parameter form, save/test/delete. */
export function RuleCard({ rule, info, onTest, testing, testHint }: Props) {
  const t = useT();
  const qc = useQueryClient();
  const sortable = useSortable({ id: rule.id });
  const [open, setOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [draft, setDraft] = useState<Record<string, unknown>>(rule.params);
  const sig = JSON.stringify(rule.params);
  useEffect(() => setDraft(JSON.parse(sig) as Record<string, unknown>), [sig]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(rule.params);
  const invalidate = () => void qc.invalidateQueries({ queryKey: ["providers"] });
  const save = useMutation({
    meta: { inline: true },
    mutationFn: () => api.patchRule(rule.id, { params: draft }),
    onSuccess: invalidate,
  });
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => api.patchRule(rule.id, { enabled }),
    onSuccess: invalidate,
  });
  const del = useMutation({
    meta: { inline: true },
    mutationFn: () => api.deleteRule(rule.id),
    onSuccess: () => {
      setConfirmDelete(false);
      invalidate();
    },
  });
  const ruleName = info ? ruleTypeLabel(info) : rule.type;
  useFormGuard({
    id: `rule:${rule.id}`,
    label: t("settings.ruleOf", { name: ruleName }),
    dirty,
    saving: save.isPending,
    valid: true,
    save: () => save.mutateAsync(),
    discard: () => setDraft(JSON.parse(sig) as Record<string, unknown>),
  });

  const style = { transform: CSS.Transform.toString(sortable.transform), transition: sortable.transition };
  return (
    <div
      ref={sortable.setNodeRef}
      style={style}
      className={`rounded-md border bg-white dark:bg-zinc-900 ${
        sortable.isDragging ? "z-10 shadow-lg" : ""
      } ${rule.enabled ? "border-zinc-200 dark:border-zinc-700" : "border-dashed border-zinc-300 opacity-60 dark:border-zinc-700"}`}
    >
      <div className="flex items-center gap-2 px-2 py-2">
        <button
          className="cursor-grab touch-none rounded px-1 py-1 text-zinc-500 dark:text-zinc-400 hover:text-zinc-800 dark:hover:text-zinc-200"
          aria-label={t("settings.dragToReorder", { name: ruleName })}
          {...sortable.attributes}
          {...sortable.listeners}
        >
          <GripVertical size={16} aria-hidden />
        </button>
        <input
          type="checkbox"
          checked={rule.enabled}
          onChange={(e) => toggle.mutate(e.target.checked)}
          aria-label={t(rule.enabled ? "settings.disableRuleNamed" : "settings.enableRuleNamed", { name: ruleName })}
          title={rule.enabled ? t("settings.disable") : t("settings.enabled2")}
        />
        <button className="min-w-0 flex-1 rounded text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
          <div className="truncate text-sm font-medium">
            {ruleName}
          </div>
          {/* collapsed: two lines at most (the full text in the tooltip); expanded: all of it, the card grows */}
          <div
            className={`text-xs text-zinc-500 dark:text-zinc-400 ${open ? "whitespace-normal" : "line-clamp-2"}`}
            title={info ? ruleTypeDescription(info) : undefined}
            data-testid="rule-description"
          >
            {info ? ruleTypeDescription(info) : t("settings.unknownType", { type: rule.type })}
          </div>
          <SchemaSummary ruleType={rule.type} params={draft} />
        </button>
        {dirty && <Badge tone="accent">{t("settings.modified")}</Badge>}
        <Button size="sm" icon={FlaskConical} disabled={testing} onClick={() => onTest(draft)} title={testing && testHint ? testHint : t("settings.testThisRule")} data-testid="rule-test">
          {t("settings.test")}
        </Button>
        <Button
          size="sm"
          iconOnly
          icon={open ? ChevronUp : ChevronDown}
          label={t(open ? "settings.collapseRule" : "settings.expandRule", { name: ruleName })}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        />
      </div>
      {open && info && (
        <div className="space-y-3 border-t border-zinc-200 p-3 dark:border-zinc-700">
          <RuleForm fields={info.fields} params={draft} onChange={setDraft} ruleType={rule.type} />
          {(save.error || del.error) && <Alert tone="error">{(save.error ?? del.error)?.message}</Alert>}
          <div className="flex gap-2">
            <Button variant="danger-ghost" icon={Trash2} className="ml-auto" disabled={del.isPending} onClick={() => setConfirmDelete(true)}>
              {t("settings.deleteRule")}
            </Button>
          </div>
        </div>
      )}
      <ConfirmDialog
        open={confirmDelete}
        title={t("settings.deleteRuleQuestion", { name: ruleName })}
        message={t("settings.theRuleIs")}
        confirmLabel={t("settings.deleteRule")}
        danger
        busy={del.isPending}
        onConfirm={() => del.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

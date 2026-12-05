import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { RuleDef, RuleTypeInfo } from "../api/types";
import { RuleForm } from "./RuleForm";

interface Props {
  rule: RuleDef;
  info: RuleTypeInfo | undefined;
  onTest: (params: Record<string, unknown>) => void;
  testing: boolean;
}

/** One pipeline step: drag handle, enable switch, generic parameter form, save/test/delete. */
export function RuleCard({ rule, info, onTest, testing }: Props) {
  const qc = useQueryClient();
  const sortable = useSortable({ id: rule.id });
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Record<string, unknown>>(rule.params);
  const sig = JSON.stringify(rule.params);
  useEffect(() => setDraft(JSON.parse(sig) as Record<string, unknown>), [sig]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(rule.params);
  const invalidate = () => void qc.invalidateQueries({ queryKey: ["providers"] });
  const save = useMutation({
    mutationFn: () => api.patchRule(rule.id, { params: draft }),
    onSuccess: invalidate,
  });
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => api.patchRule(rule.id, { enabled }),
    onSuccess: invalidate,
  });
  const del = useMutation({ mutationFn: () => api.deleteRule(rule.id), onSuccess: invalidate });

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
          className="cursor-grab touch-none px-1 text-zinc-400 hover:text-zinc-700"
          aria-label="Trascina per riordinare"
          {...sortable.attributes}
          {...sortable.listeners}
        >
          ⋮⋮
        </button>
        <input
          type="checkbox"
          checked={rule.enabled}
          onChange={(e) => toggle.mutate(e.target.checked)}
          title={rule.enabled ? "Disattiva" : "Attiva"}
        />
        <button className="min-w-0 flex-1 text-left" onClick={() => setOpen(!open)}>
          <div className="truncate text-sm font-medium">
            {info?.label ?? rule.type}
            {info?.is_check && <span className="ml-2 text-xs font-normal text-zinc-500">(solo avvisi)</span>}
          </div>
          <div className="truncate text-xs text-zinc-500">{info?.description ?? `Tipo sconosciuto: ${rule.type}`}</div>
        </button>
        {dirty && <span className="badge">modificata</span>}
        <button className="btn !py-0.5" disabled={testing} onClick={() => onTest(draft)} title="Prova questa regola sull'album scelto">
          Prova
        </button>
        <button className="btn !py-0.5" onClick={() => setOpen(!open)}>
          {open ? "▴" : "▾"}
        </button>
      </div>
      {open && info && (
        <div className="space-y-3 border-t border-zinc-200 p-3 dark:border-zinc-700">
          <RuleForm fields={info.fields} params={draft} onChange={setDraft} />
          {(save.error || del.error) && <p className="text-sm text-red-600">{(save.error ?? del.error)?.message}</p>}
          <div className="flex gap-2">
            <button className="btn btn-primary" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
              Salva
            </button>
            <button className="btn" disabled={!dirty} onClick={() => setDraft(rule.params)}>
              Annulla modifiche
            </button>
            <button className="btn btn-danger ml-auto" disabled={del.isPending} onClick={() => del.mutate()}>
              Elimina regola
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

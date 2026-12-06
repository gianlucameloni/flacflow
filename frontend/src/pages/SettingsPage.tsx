import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { Hints, ProviderDef } from "../api/types";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { PipelineEditor } from "../components/PipelineEditor";
import { regexError } from "../components/RuleForm";
import { ExportSettingsPanel } from "../components/ExportSettings";
import { GeneralSettingsPanel } from "../components/GeneralSettings";
import { HistoryPanel } from "../components/HistoryPanel";
import { SettingsFilePanel } from "../components/SettingsFile";
import { TemplateTester } from "../components/TemplateTester";
import { usePersistentState } from "../hooks/usePersistentState";

const inputCls =
  "w-full rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-950";

function HintField({
  label,
  value,
  onChange,
  regex,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  regex?: boolean;
}) {
  const err = regex ? regexError(value) : null;
  return (
    <div>
      <label className="mb-0.5 block text-xs font-medium">{label}</label>
      <input className={`${inputCls} font-mono ${err ? "!border-red-500" : ""}`} value={value} onChange={(e) => onChange(e.target.value)} />
      {err && <p className="text-xs text-red-600">Regex non valida: {err}</p>}
    </div>
  );
}

function ProviderEditor({ provider }: { provider: ProviderDef }) {
  const qc = useQueryClient();
  const [name, setName] = useState(provider.name);
  const [hints, setHints] = useState<Hints>(provider.hints);
  const [confirmDelete, setConfirmDelete] = useState(false);
  useEffect(() => {
    setName(provider.name);
    setHints(provider.hints);
  }, [provider.id, provider.name, provider.hints]);
  const invalidate = () => void qc.invalidateQueries();
  const patch = useMutation({
    mutationFn: (p: { name?: string; use_common?: boolean; hints?: Hints }) => api.patchProvider(provider.id, p),
    onSuccess: invalidate,
  });
  const dup = useMutation({ mutationFn: () => api.duplicateProvider(provider.id), onSuccess: invalidate });
  const del = useMutation({
    mutationFn: () => api.deleteProvider(provider.id),
    onSuccess: () => {
      setConfirmDelete(false);
      invalidate();
    },
  });
  const hintsDirty = JSON.stringify(hints) !== JSON.stringify(provider.hints);
  const hintsInvalid = !!regexError(hints.path_regex) || !!regexError(hints.tag_regex);

  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-48 flex-1">
            <label className="mb-0.5 block text-xs font-medium">Nome</label>
            <input
              className={inputCls}
              value={name}
              onChange={(e) => setName(e.target.value)}
              onBlur={() => name.trim() && name !== provider.name && patch.mutate({ name })}
              onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
            />
          </div>
          <label className="flex items-center gap-2 pb-1 text-sm">
            <input type="checkbox" checked={provider.use_common} onChange={(e) => patch.mutate({ use_common: e.target.checked })} />
            Usa pipeline Comune (dopo questa)
          </label>
          <button className="btn" onClick={() => dup.mutate()}>
            Duplica
          </button>
          <button className="btn btn-danger" onClick={() => setConfirmDelete(true)}>
            Elimina
          </button>
        </div>
        <details>
          <summary className="cursor-pointer text-sm font-medium">Indizi per il suggerimento automatico</summary>
          <div className="mt-2 grid gap-3 sm:grid-cols-3">
            <HintField label="Percorso album (regex)" regex value={hints.path_regex} onChange={(v) => setHints({ ...hints, path_regex: v })} />
            <HintField label="Tag (nome, es. COMMENT)" value={hints.tag_key} onChange={(v) => setHints({ ...hints, tag_key: v })} />
            <HintField label="Valore del tag (regex)" regex value={hints.tag_regex} onChange={(v) => setHints({ ...hints, tag_regex: v })} />
          </div>
          <p className="mt-1 text-xs text-zinc-500">
            Punteggio = percentuale di file che corrispondono alle regex «Tag da percorso» + 0,25 per ogni indizio soddisfatto.
          </p>
          <button className="btn mt-2" disabled={!hintsDirty || hintsInvalid || patch.isPending} onClick={() => patch.mutate({ hints })}>
            Salva indizi
          </button>
        </details>
        {(patch.error || dup.error || del.error) && (
          <p className="text-sm text-red-600">{(patch.error ?? dup.error ?? del.error)?.message}</p>
        )}
      </div>
      <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-500">Pipeline di {provider.name}</h2>
      <PipelineEditor providerId={provider.id} rules={provider.rules} />
      <ConfirmDialog
        open={confirmDelete}
        title={`Eliminare «${provider.name}»?`}
        message="Le regole del provider vengono eliminate e gli album che lo usano restano senza provider."
        confirmLabel="Elimina"
        danger
        onConfirm={() => del.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

function ProviderSettings() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const [selected, setSelected] = useState<number | "common">("common");
  const [newName, setNewName] = useState("");
  const create = useMutation({
    mutationFn: () => api.createProvider(newName.trim()),
    onSuccess: (p) => {
      setNewName("");
      setSelected(p.id);
      void qc.invalidateQueries({ queryKey: ["providers"] });
    },
  });
  if (q.isLoading) return <p className="text-sm text-zinc-500">Caricamento…</p>;
  if (q.error) return <p className="text-sm text-red-600">{q.error.message}</p>;
  const data = q.data!;
  const current = selected === "common" ? null : data.providers.find((p) => p.id === selected);
  const item = (active: boolean) =>
    `block w-full rounded-md px-3 py-1.5 text-left text-sm ${
      active ? "bg-indigo-50 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "hover:bg-zinc-100 dark:hover:bg-zinc-800"
    }`;
  return (
    <div className="grid gap-4 md:grid-cols-[220px_1fr]">
      <aside className="card h-fit space-y-1 p-2">
        {data.providers.map((p) => (
          <button key={p.id} className={item(selected === p.id)} onClick={() => setSelected(p.id)}>
            {p.name} <span className="text-xs text-zinc-500">({p.rules.length})</span>
          </button>
        ))}
        <div className="my-1 border-t border-zinc-200 dark:border-zinc-700" />
        <button className={item(selected === "common")} onClick={() => setSelected("common")}>
          Pipeline Comune <span className="text-xs text-zinc-500">({data.common.length})</span>
        </button>
        <form
          className="flex gap-1 pt-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (newName.trim()) create.mutate();
          }}
        >
          <input className={inputCls} placeholder="Nuovo provider" value={newName} onChange={(e) => setNewName(e.target.value)} />
          <button className="btn !px-2" type="submit" disabled={!newName.trim() || create.isPending} title="Aggiungi provider">
            +
          </button>
        </form>
        {create.error && <p className="px-1 text-xs text-red-600">{create.error.message}</p>}
      </aside>
      <section className="min-w-0">
        {selected === "common" ? (
          <div className="space-y-3">
            <div className="card p-4">
              <h2 className="text-lg font-semibold">Pipeline Comune</h2>
              <p className="text-sm text-zinc-500">Eseguita dopo la pipeline del provider (se «usa pipeline Comune» è attivo) e per gli album senza provider.</p>
            </div>
            <PipelineEditor providerId={null} rules={data.common} />
          </div>
        ) : current ? (
          <ProviderEditor provider={current} />
        ) : (
          <p className="text-sm text-zinc-500">Provider non trovato.</p>
        )}
      </section>
    </div>
  );
}

export function SettingsPage() {
  const [tab, setTab] = usePersistentState<"providers" | "export" | "general" | "history" | "file" | "template">("flacflow.settingsTab", "providers");
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Impostazioni</h1>
      <div className="inline-flex rounded-md border border-zinc-300 p-0.5 dark:border-zinc-700" role="tablist">
        {(
          [
            ["providers", "Provider"],
            ["export", "Export"],
            ["general", "Generali"],
            ["history", "Storico export"],
            ["file", "Importa / esporta"],
            ["template", "Prova template"],
          ] as const
        ).map(([v, label]) => (
          <button
            key={v}
            role="tab"
            aria-selected={tab === v}
            onClick={() => setTab(v)}
            className={`rounded px-3 py-1 text-sm font-medium ${
              tab === v ? "bg-indigo-600 text-white" : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "providers" ? <ProviderSettings /> : tab === "export" ? <ExportSettingsPanel /> : tab === "general" ? <GeneralSettingsPanel /> : tab === "history" ? <HistoryPanel /> : tab === "file" ? <SettingsFilePanel /> : <TemplateTester />}
    </div>
  );
}

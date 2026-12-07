import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Copy, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { api } from "../api/client";
import type { AutoOptions, Hints, ProviderDef } from "../api/types";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { PipelineEditor } from "../components/PipelineEditor";
import { AutoModeEditor, HintsEditor, HintsTester, hintsInvalid } from "../components/ProviderDetection";
import { BackupSettingsPanel } from "../components/BackupSettings";
import { ExportSettingsPanel } from "../components/ExportSettings";
import { GeneralSettingsPanel } from "../components/GeneralSettings";
import { MediaServerSettingsPanel } from "../components/MediaServerSettings";
import { NotificationSettingsPanel } from "../components/NotificationSettings";
import { SavedMark, SettingsGuard, useSavedFlash } from "../components/SettingsSaveBar";
import { useFormGuard, useLeave } from "../hooks/useUnsaved";
import { SettingsFilePanel } from "../components/SettingsFile";
import { TemplateTester } from "../components/TemplateTester";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Field } from "../components/ui/Field";
import { PageHeader } from "../components/ui/PageHeader";
import { Spinner } from "../components/ui/Spinner";
import { TabPanel, Tabs } from "../components/ui/Tabs";
import { usePersistentState } from "../hooks/usePersistentState";

function ProviderEditor({ provider }: { provider: ProviderDef }) {
  const qc = useQueryClient();
  const [name, setName] = useState(provider.name);
  const [hints, setHints] = useState<Hints>(provider.hints);
  const [auto, setAuto] = useState<AutoOptions>(provider.auto);
  const wsStatus = useQuery({ queryKey: ["workspace"], queryFn: api.workspace }).data?.status;
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [saved, flashSaved] = useSavedFlash();
  useEffect(() => {
    setName(provider.name);
    setHints(provider.hints);
    setAuto(provider.auto);
  }, [provider.id, provider.name, provider.hints, provider.auto]);
  const invalidate = () => void qc.invalidateQueries();
  // name and "usa pipeline Comune" save on their own («Salvato»); the hints are a form with the sticky save bar
  const patch = useMutation({
    meta: { inline: true },
    mutationFn: (p: { name?: string; use_common?: boolean; hints?: Hints; auto?: AutoOptions }) => api.patchProvider(provider.id, p),
    onSuccess: (_d, vars) => {
      invalidate();
      if (!vars.hints && !vars.auto) flashSaved();
    },
  });
  const dup = useMutation({ meta: { inline: true }, mutationFn: () => api.duplicateProvider(provider.id), onSuccess: invalidate });
  const del = useMutation({
    meta: { inline: true },
    mutationFn: () => api.deleteProvider(provider.id),
    onSuccess: () => {
      setConfirmDelete(false);
      invalidate();
    },
  });
  const hintsDirty = JSON.stringify(hints) !== JSON.stringify(provider.hints) || JSON.stringify(auto) !== JSON.stringify(provider.auto);
  const invalid = hintsInvalid(hints);
  useFormGuard({
    id: `hints:${provider.id}`,
    label: `Indizi di «${provider.name}»`,
    dirty: hintsDirty,
    saving: patch.isPending,
    valid: !invalid,
    save: () => patch.mutateAsync({ hints, auto }),
    discard: () => {
      setHints(provider.hints);
      setAuto(provider.auto);
    },
  });

  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Nome" className="min-w-48 flex-1">
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              onBlur={() => name.trim() && name !== provider.name && patch.mutate({ name })}
              onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
            />
          </Field>
          <label className="flex items-center gap-2 pb-1 text-sm">
            <input type="checkbox" checked={provider.use_common} onChange={(e) => patch.mutate({ use_common: e.target.checked })} />
            Usa pipeline Comune (dopo questa)
          </label>
          <span className="pb-1">
            <SavedMark show={saved} />
          </span>
          <Button icon={Copy} onClick={() => dup.mutate()}>
            Duplica
          </Button>
          <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
            Elimina provider
          </Button>
        </div>
        <details data-testid="provider-hints">
          <summary className="cursor-pointer rounded text-sm font-medium">Riconoscimento del provider (indizi)</summary>
          <div className="mt-2 space-y-3">
            <HintsEditor hints={hints} onChange={setHints} />
            <HintsTester providerId={provider.id} hints={hints} hasWorkspace={wsStatus === "loaded"} />
          </div>
        </details>
        <details data-testid="provider-auto" open={provider.auto.enabled}>
          <summary className="cursor-pointer rounded text-sm font-medium">
            Modalità automatica {provider.auto.enabled ? "(attiva)" : "(spenta)"}
          </summary>
          <div className="mt-2">
            <AutoModeEditor auto={auto} onChange={setAuto} />
          </div>
        </details>
        {(patch.error || dup.error || del.error) && (
          <Alert tone="error">{(patch.error ?? dup.error ?? del.error)?.message}</Alert>
        )}
      </div>
      <h2 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">Pipeline di {provider.name}</h2>
      <PipelineEditor providerId={provider.id} rules={provider.rules} />
      <ConfirmDialog
        open={confirmDelete}
        title={`Eliminare «${provider.name}»?`}
        message="Le regole del provider vengono eliminate e gli album che lo usano restano senza provider."
        confirmLabel="Elimina provider"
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
  const leave = useLeave();
  const create = useMutation({
    meta: { inline: true },
    mutationFn: () => api.createProvider(newName.trim()),
    onSuccess: (p) => {
      setNewName("");
      setSelected(p.id);
      void qc.invalidateQueries({ queryKey: ["providers"] });
    },
  });
  if (q.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  if (q.error) return <Alert tone="error">{q.error.message}</Alert>;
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
          <button key={p.id} className={item(selected === p.id)} onClick={() => leave(() => setSelected(p.id))}>
            {p.name} <span className="text-xs text-zinc-500 dark:text-zinc-400">({p.rules.length})</span>
          </button>
        ))}
        <div className="my-1 border-t border-zinc-200 dark:border-zinc-700" />
        <button className={item(selected === "common")} onClick={() => leave(() => setSelected("common"))}>
          Pipeline Comune <span className="text-xs text-zinc-500 dark:text-zinc-400">({data.common.length})</span>
        </button>
        <form
          className="flex gap-1 pt-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (newName.trim()) create.mutate();
          }}
        >
          <input className="input" placeholder="Nuovo provider" aria-label="Nome del nuovo provider" value={newName} onChange={(e) => setNewName(e.target.value)} />
          <Button type="submit" iconOnly icon={Plus} label="Aggiungi provider" disabled={!newName.trim() || create.isPending} />
        </form>
        {create.error && <p className="px-1 text-xs text-red-700 dark:text-red-400">{create.error.message}</p>}
      </aside>
      <section className="min-w-0">
        {selected === "common" ? (
          <div className="space-y-3">
            <div className="card p-4">
              <h2 className="text-lg font-semibold">Pipeline Comune</h2>
              <p className="text-sm text-zinc-500 dark:text-zinc-400">Eseguita dopo la pipeline del provider (se «usa pipeline Comune» è attivo) e per gli album senza provider.</p>
            </div>
            <PipelineEditor providerId={null} rules={data.common} />
          </div>
        ) : current ? (
          <ProviderEditor provider={current} />
        ) : (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">Provider non trovato.</p>
        )}
      </section>
    </div>
  );
}

type SettingsTab = "providers" | "export" | "general" | "notifications" | "media" | "backup" | "file" | "template";

function SettingsContent() {
  const [stored, setTab] = usePersistentState<string>("flacflow.settingsTab", "providers");
  // "history" used to be a tab here: it moved to Export › Storico
  const tab = (["providers", "export", "general", "notifications", "media", "backup", "file", "template"].includes(stored) ? stored : "providers") as SettingsTab;
  const leave = useLeave();
  const wanted = (useSearch({ strict: false }) as { tab?: string }).tab;
  const navigate = useNavigate();
  useEffect(() => {
    if (wanted !== "export") return;
    setTab("export");
    void navigate({ to: "/settings", search: {}, replace: true });
  }, [wanted, setTab, navigate]);
  const panel = (v: SettingsTab, node: React.ReactNode) => (
    <TabPanel idPrefix="settings" value={v} active={tab === v}>
      {node}
    </TabPanel>
  );
  return (
    <div className="space-y-4">
      <PageHeader
        title="Impostazioni"
        subtitle="Provider e pipeline, profili di export, preferenze generali e strumenti di prova."
        actions={
          <Link to="/export" search={{ view: "history" }} className="link inline-flex items-center gap-1 text-sm" data-testid="history-link">
            Storico degli export <ArrowRight size={14} aria-hidden />
          </Link>
        }
      />
      <Tabs
        label="Sezioni delle impostazioni"
        idPrefix="settings"
        value={tab}
        onChange={(v) => leave(() => setTab(v))}
        items={[
          { value: "providers", label: "Provider" },
          { value: "export", label: "Export" },
          { value: "general", label: "Generali" },
          { value: "notifications", label: "Notifiche" },
          { value: "media", label: "Media server" },
          { value: "backup", label: "Backup" },
          { value: "file", label: "Importa / esporta" },
          { value: "template", label: "Prova template" },
        ]}
      />
      {panel("providers", <ProviderSettings />)}
      {panel("export", <ExportSettingsPanel />)}
      {panel("general", <GeneralSettingsPanel />)}
      {panel("notifications", <NotificationSettingsPanel />)}
      {panel("media", <MediaServerSettingsPanel />)}
      {panel("backup", <BackupSettingsPanel onOpenImport={() => leave(() => setTab("file"))} />)}
      {panel("file", <SettingsFilePanel />)}
      {panel("template", <TemplateTester />)}
    </div>
  );
}

export function SettingsPage() {
  return (
    <SettingsGuard>
      <SettingsContent />
    </SettingsGuard>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "@tanstack/react-router";
import { api } from "../api/client";
import type { Hints, ProviderDef } from "../api/types";
import { useFormGuard, useLeave } from "../hooks/useUnsaved";
import { useT } from "../i18n";
import { ConfirmDialog } from "./ConfirmDialog";
import { HintsEditor, HintsTester, hintsInvalid } from "./ProviderDetection";
import { PipelineEditor } from "./PipelineEditor";
import { RuleSuggestionCard } from "./RuleSuggestionCard";
import { Loading, SectionShell, SettingsLink, useSettingsNav } from "./SettingsShell";
import { SavedMark, useSavedFlash } from "./SettingsSaveBar";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";

function ProviderEditor({ provider }: { provider: ProviderDef }) {
  const t = useT();
  const qc = useQueryClient();
  const [name, setName] = useState(provider.name);
  const [hints, setHints] = useState<Hints>(provider.hints);
  const wsStatus = useQuery({ queryKey: ["workspace"], queryFn: api.workspace }).data?.status;
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [saved, flashSaved] = useSavedFlash();
  useEffect(() => {
    setName(provider.name);
    setHints(provider.hints);
  }, [provider.id, provider.name, provider.hints]);
  const invalidate = () => void qc.invalidateQueries();
  // only the "usa regole comuni" toggle saves on its own («Salvato»); name and clues are a form with the sticky save bar
  const patch = useMutation({
    meta: { inline: true },
    mutationFn: (p: { name?: string; use_common?: boolean; hints?: Hints }) => api.patchProvider(provider.id, p),
    onSuccess: (_d, vars) => {
      invalidate();
      if (vars.use_common !== undefined) flashSaved();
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
  const nameOk = name.trim() !== "";
  const hintsDirty = (nameOk && name.trim() !== provider.name) || JSON.stringify(hints) !== JSON.stringify(provider.hints);
  const invalid = hintsInvalid(hints);
  useFormGuard({
    id: `hints:${provider.id}`,
    label: t("settings.cluesOf", { name: provider.name }),
    dirty: hintsDirty,
    saving: patch.isPending,
    valid: !invalid && nameOk,
    save: () => patch.mutateAsync({ name: name.trim(), hints }),
    discard: () => {
      setName(provider.name);
      setHints(provider.hints);
    },
  });

  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t("common.name")} className="min-w-48 flex-1">
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <label className="flex items-center gap-2 pb-1 text-sm">
            <input type="checkbox" checked={provider.use_common} onChange={(e) => patch.mutate({ use_common: e.target.checked })} />
            {t("settings.useCommonRules")}
          </label>
          <span className="pb-1">
            <SavedMark show={saved} />
          </span>
          <Button icon={Copy} onClick={() => dup.mutate()}>
            {t("common.duplicate")}
          </Button>
          <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
            {t("settings.deleteProvider")}
          </Button>
        </div>
        <details data-testid="provider-hints">
          <summary className="cursor-pointer rounded text-sm font-medium">{t("settings.providerRecognitionClues")}</summary>
          <div className="mt-2 space-y-3">
            <HintsEditor hints={hints} onChange={setHints} />
            <HintsTester providerId={provider.id} hints={hints} hasWorkspace={wsStatus === "loaded"} />
          </div>
        </details>
        <p className="text-sm" data-testid="provider-auto">
          {t.rich("settingsSec.autoLine", {
            state: <strong>{provider.auto.enabled ? t("settingsSec.autoOn") : t("settingsSec.autoOff")}</strong>,
            link: (
              <SettingsLink group="automation" section="auto" testId="provider-auto-link">
                {t("settingsSec.autoLineEdit")}
              </SettingsLink>
            ),
          })}
        </p>
        {(patch.error || dup.error || del.error) && (
          <Alert tone="error">{(patch.error ?? dup.error ?? del.error)?.message}</Alert>
        )}
      </div>
      <h2 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("settings.rulesOf", { name: provider.name })}</h2>
      <PipelineEditor providerId={provider.id} rules={provider.rules} />
      <ConfirmDialog
        open={confirmDelete}
        title={t("settings.deleteQuestion", { name: provider.name })}
        message={t("settings.theProviderS")}
        confirmLabel={t("settings.deleteProvider")}
        danger
        onConfirm={() => del.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

export function RulesSection() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const nav = useSettingsNav();
  const [selected, setSelected] = useState<number | "common">(nav.provider ?? "common");
  const [newName, setNewName] = useState("");
  const leave = useLeave();
  // a link from the app («Regole di questo provider») names the provider to show
  useEffect(() => {
    if (nav.provider !== null) setSelected(nav.provider);
  }, [nav.provider]);
  const create = useMutation({
    meta: { inline: true },
    mutationFn: () => api.createProvider(newName.trim()),
    onSuccess: (p) => {
      setNewName("");
      setSelected(p.id);
      void qc.invalidateQueries({ queryKey: ["providers"] });
    },
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <Alert tone="error">{q.error.message}</Alert>;
  const data = q.data!;
  const current = selected === "common" ? null : data.providers.find((p) => p.id === selected);
  const item = (active: boolean) =>
    `block w-full rounded-md px-3 py-1.5 text-left text-sm ${
      active ? "bg-indigo-50 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "hover:bg-zinc-100 dark:hover:bg-zinc-800"
    }`;
  return (
    <SectionShell
      testId="section-rules"
      title={t("settingsNav.rules")}
      intro={t("settingsSec.rulesIntro")}
      effect={t.rich("settingsSec.rulesEffect", { link: <Link to="/" className="link">{t("common.runRules")}</Link> })}
    >
    <div className="grid gap-4 md:grid-cols-[220px_1fr]">
      <aside className="card h-fit space-y-1 p-2">
        {data.providers.map((p) => (
          <button key={p.id} className={item(selected === p.id)} onClick={() => leave(() => setSelected(p.id))}>
            {p.name} <span className="text-xs text-zinc-500 dark:text-zinc-400">({p.rules.length})</span>
          </button>
        ))}
        <div className="my-1 border-t border-zinc-200 dark:border-zinc-700" />
        <button className={item(selected === "common")} onClick={() => leave(() => setSelected("common"))}>
          {t("settings.commonRules")} <span className="text-xs text-zinc-500 dark:text-zinc-400">({data.common.length})</span>
        </button>
        <form
          className="flex gap-1 pt-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (newName.trim()) create.mutate();
          }}
        >
          <input className="input" placeholder={t("settings.newProvider")} aria-label={t("settings.newProviderName")} value={newName} onChange={(e) => setNewName(e.target.value)} />
          <Button type="submit" iconOnly icon={Plus} label={t("settings.addProvider")} disabled={!newName.trim() || create.isPending} />
        </form>
        {create.error && <p className="px-1 text-xs text-red-700 dark:text-red-400">{create.error.message}</p>}
      </aside>
      <section className="min-w-0">
        {selected === "common" ? (
          <div className="space-y-3">
            <div className="card p-4">
              <h2 className="text-lg font-semibold">{t("settings.commonRules")}</h2>
              <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.runsAfterThe")}</p>
            </div>
            <RuleSuggestionCard types={data.rule_suggestion} />
            <PipelineEditor providerId={null} rules={data.common} />
          </div>
        ) : current ? (
          <ProviderEditor provider={current} />
        ) : (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.providerNotFound")}</p>
        )}
      </section>
    </div>
    </SectionShell>
  );
}


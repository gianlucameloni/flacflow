import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "@tanstack/react-router";
import { api } from "../api/client";
import type { Hints, ProviderDef, RuleDef } from "../api/types";
import { useFormGuard, useLeave } from "../hooks/useUnsaved";
import { useT } from "../i18n";
import { ConfirmDialog } from "./ConfirmDialog";
import { HintsEditor, HintsTester, hintsInvalid } from "./ProviderDetection";
import { PipelineEditor } from "./PipelineEditor";
import { RuleSuggestionCard } from "./RuleSuggestionCard";
import { SectionShell, SettingsLink, useSettingsNav } from "./SettingsShell";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { QueryState } from "./ui/QueryState";

function ProviderEditor({ provider, common }: { provider: ProviderDef; common: RuleDef[] }) {
  const t = useT();
  const qc = useQueryClient();
  const [name, setName] = useState(provider.name);
  const [hints, setHints] = useState<Hints>(provider.hints);
  const wsStatus = useQuery({ queryKey: ["workspace"], queryFn: api.workspace }).data?.status;
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [useCommon, setUseCommon] = useState(provider.use_common);
  useEffect(() => setUseCommon(provider.use_common), [provider.use_common]);
  useEffect(() => {
    setName(provider.name);
    setHints(provider.hints);
  }, [provider.id, provider.name, provider.hints]);
  const invalidate = () => void qc.invalidateQueries();
  const patch = useMutation({
    meta: { inline: true },
    mutationFn: (p: { name?: string; use_common?: boolean; hints?: Hints }) => api.patchProvider(provider.id, p),
    onSuccess: invalidate,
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
    label: useCommon !== provider.use_common ? t("settings.rulesOf", { name: provider.name }) : t("settings.cluesOf", { name: provider.name }),
    dirty: hintsDirty || useCommon !== provider.use_common,
    saving: patch.isPending,
    valid: !invalid && nameOk,
    save: () => patch.mutateAsync({
      ...(hintsDirty ? { name: name.trim(), hints } : {}),
      ...(useCommon !== provider.use_common ? { use_common: useCommon } : {}),
    }),
    discard: () => {
      setUseCommon(provider.use_common);
      setName(provider.name);
      setHints(provider.hints);
    },
  });

  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t("common.name")} className="min-w-[min(12rem,100%)] flex-1">
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <label className="flex items-center gap-2 pb-1 text-sm">
            <input type="checkbox" checked={useCommon} onChange={(e) => setUseCommon(e.target.checked)} />
            {t("settings.useCommonRules")}
          </label>
          <Button icon={Copy} onClick={() => dup.mutate()}>
            {t("common.duplicate")}
          </Button>
          <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
            {t("settings.deleteProvider")}
          </Button>
        </div>
        <details data-testid="provider-hints">
          <summary className="cursor-pointer rounded-chip text-sm font-medium">{t("settings.providerRecognitionClues")}</summary>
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
      <PipelineEditor providerId={provider.id} rules={provider.rules} common={useCommon ? common : []} />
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
  if (!q.data) return <QueryState of={[q]} />;
  const data = q.data;
  const current = selected === "common" ? null : data.providers.find((p) => p.id === selected);
  const item = (active: boolean) =>
    `block w-full rounded-control px-3 py-1.5 text-left text-sm ${
      active ? "bg-indigo-50 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "hover:bg-zinc-100 dark:hover:bg-zinc-800"
    }`;
  return (
    <SectionShell
      testId="section-rules" scope="shared"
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
            if (newName.trim()) leave(() => create.mutate());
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
          <ProviderEditor key={current.id} provider={current} common={data.common} />
        ) : (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.providerNotFound")}</p>
        )}
      </section>
    </div>
    </SectionShell>
  );
}


import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { useEffect, useState } from "react";
import type { ExportRoot } from "../api/types";
import { setLangChoice, useLangChoice, useT, type LangChoice } from "../i18n";
import { ReleaseCheck } from "./ReleaseCheck";
import { Loading, SectionShell, useGeneral, useGeneralForm } from "./SettingsShell";
import { Alert } from "./ui/Alert";
import { Field } from "./ui/Field";

/** System › Lingua: the interface language (this browser only, applied at once). */
export function LanguageSection() {
  const t = useT();
  const [langChoice] = useLangChoice();
  return (
    <SectionShell testId="section-language" title={t("settingsNav.language")} intro={t("settingsSec.languageIntro")} effect={t("settingsSec.languageEffect")}>
      <div className="card space-y-3 p-4" data-testid="general-settings">
        <Field label={t("settings.interfaceLanguage")} hint={t("settings.languageHint")}>
          <select className="select w-auto" value={langChoice} onChange={(e) => setLangChoice(e.target.value as LangChoice)} data-testid="language-select">
            <option value="auto">{t("settings.languageAuto")}</option>
            <option value="it">Italiano</option>
            <option value="en">English</option>
          </select>
        </Field>
      </div>
    </SectionShell>
  );
}

function ExperimentalForm({ saved }: { saved: boolean }) {
  const t = useT();
  const [enabled, setEnabled] = useState(saved);
  useEffect(() => setEnabled(saved), [saved]);
  const save = useGeneralForm({
    id: "general:experimental",
    label: t("settingsNav.experimental"),
    dirty: enabled !== saved,
    valid: true,
    body: () => ({ accuraterip_enabled: enabled }),
    reset: () => setEnabled(saved),
  });
  return (
    <div className="card space-y-2 p-4">
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={enabled}
          disabled={save.isPending}
          onChange={(event) => setEnabled(event.target.checked)}
          aria-describedby="accuraterip-setting-help"
        />
        {t("settingsSec.accurateRipEnable")}
      </label>
      <p className="text-xs text-zinc-500 dark:text-zinc-400" id="accuraterip-setting-help">{t("settingsSec.accurateRipHelp")}</p>
    </div>
  );
}

export function ExperimentalSection() {
  const t = useT();
  const query = useGeneral();
  return (
    <SectionShell
      testId="section-experimental"
      title={t("settingsNav.experimental")}
      intro={t("settingsSec.experimentalIntro")}
      effect={t("settingsSec.experimentalEffect")}
    >
      {query.error ? <Alert tone="error">{query.error.message}</Alert> : query.data ? <ExperimentalForm saved={query.data.accuraterip_enabled === true} /> : <Loading />}
    </SectionShell>
  );
}

function RootsBlock({ title, roots, empty }: { title: string; roots: ExportRoot[]; empty: string }) {
  const t = useT();
  return (
    <div className="space-y-1">
      <h3 className="text-sm font-semibold">{title}</h3>
      {roots.length === 0 ? (
        <p className="text-sm text-zinc-500 dark:text-zinc-400">{empty}</p>
      ) : (
        roots.map((r) => (
          <Alert key={r.path} tone={r.error ? "error" : r.warning ? "warn" : "info"}>
            <span className="font-mono">{r.path}</span>: {r.error ? t.msg(r.error) : r.warning ? t.msg(r.warning) : t("settings.archiveRootAvailable")}
          </Alert>
        ))
      )}
    </div>
  );
}

/** System › Info: the version and the configuration that comes from the environment, read-only. */
export function InfoSection() {
  const t = useT();
  const q = useQuery({ queryKey: ["app-config"], queryFn: api.appConfig });
  const c = q.data;
  return (
    <SectionShell testId="section-info" title={t("settingsNav.info")} intro={t("settingsSec.infoIntro")} effect={t("settingsSec.infoEffect")}>
      {!c ? (
        <Loading />
      ) : (
        <div className="space-y-4" data-testid="info-settings">
          <div className="card space-y-1 p-4 text-sm">
            <div>
              {t("settingsSec.version")}: <code data-testid="info-version">{c.version}</code>
            </div>
            <ReleaseCheck version={c.version} />
          </div>
          <div className="card space-y-3 p-4">
            <h3 className="text-base font-semibold">{t("settingsSec.envConfig")}</h3>
            <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settingsSec.envConfigHelp")}</p>
            <RootsBlock title={t("settingsSec.exportRoots")} roots={c.export_roots} empty={t("settingsSec.noRoots")} />
            <RootsBlock title={t("settingsSec.archiveRoots")} roots={c.archive_roots} empty={t("settingsSec.noRoots")} />
            <RootsBlock title={t("settingsSec.referenceRoots")} roots={c.reference_roots} empty={t("settingsSec.noRoots")} />
            <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[12rem_1fr]">
              <dt className="text-zinc-500 dark:text-zinc-400">{t("settingsSec.staging")}</dt>
              <dd>
                <code data-testid="info-staging">{c.staging}</code>
              </dd>
              <dt className="text-zinc-500 dark:text-zinc-400">{t("settingsSec.lrclibUrl")}</dt>
              <dd>
                <code data-testid="info-lrclib">{c.lrclib_url}</code>
              </dd>
              <dt className="text-zinc-500 dark:text-zinc-400">{t("settingsSec.allowedHosts")}</dt>
              <dd>
                <code data-testid="info-hosts">{c.allowed_hosts.join(", ")}</code>
                {c.allowed_hosts.includes("*") && <span className="ml-2 text-xs text-zinc-500 dark:text-zinc-400">({t("settingsSec.anyHost")})</span>}
              </dd>
            </dl>
          </div>
        </div>
      )}
    </SectionShell>
  );
}

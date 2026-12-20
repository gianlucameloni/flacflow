import { DiscoverySettings } from "./DiscoverySettings";
import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { type KeyboardEvent, useEffect, useState } from "react";
import { api } from "../api/client";
import type { ExportRoot } from "../api/types";
import { setLangChoice, useLangChoice, useT, type LangChoice, type MessageKey } from "../i18n";
import { THEMES, type ThemeId, useTheme } from "../theme";
import { toast } from "./Toast";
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
          <select className="select w-auto" value={langChoice} onChange={(e) => {
            void setLangChoice(e.target.value as LangChoice).catch(() => toast(t("settings.languageFailed"), "error"));
          }} data-testid="language-select">
            <option value="auto">{t("settings.languageAuto")}</option>
            <option value="it">Italiano</option>
            <option value="en">English</option>
          </select>
        </Field>
      </div>
    </SectionShell>
  );
}

const THEME_COPY: Record<ThemeId, { name: MessageKey; desc: MessageKey }> = {
  default: { name: "theme.default.name", desc: "theme.default.desc" },
  archivio: { name: "theme.archivio.name", desc: "theme.archivio.desc" },
  console: { name: "theme.console.name", desc: "theme.console.desc" },
  vetro: { name: "theme.vetro.name", desc: "theme.vetro.desc" },
};

function ThemePreview({ id }: { id: ThemeId }) {
  if (id === "default") {
    return (
      <div aria-hidden="true" className="relative h-20 w-full overflow-hidden rounded-md border border-[#d4d4d8]">
        <div className="grid h-full grid-cols-2">
          <div className="flex flex-col bg-[#f5f6f8]">
            <div className="flex h-4 items-center gap-1 border-b border-[#e4e4e7] bg-[#ffffff] px-2">
              <span className="h-2 w-2 rounded-[2px] bg-[#5145cd]" />
              <span className="h-1 w-6 rounded-full bg-[#c7d2fe]" />
            </div>
            <div className="space-y-1.5 p-2">
              <div className="h-2.5 w-3/4 rounded bg-[#ffffff] shadow-2xs ring-1 ring-[#e4e4e7]" />
              <div className="h-7 rounded bg-[#ffffff] shadow-2xs ring-1 ring-[#e4e4e7]" />
            </div>
          </div>
          <div className="flex flex-col border-l border-[#3f3f46] bg-[#101114]">
            <div className="flex h-4 items-center gap-1 border-b border-[#27272a] bg-[#191b20] px-2">
              <span className="h-2 w-2 rounded-[2px] bg-[#6255dc]" />
              <span className="h-1 w-6 rounded-full bg-[#312e81]" />
            </div>
            <div className="space-y-1.5 p-2">
              <div className="h-2.5 w-3/4 rounded bg-[#191b20] ring-1 ring-[#27272a]" />
              <div className="h-7 rounded bg-[#191b20] ring-1 ring-[#27272a]" />
            </div>
          </div>
        </div>
      </div>
    );
  }
  if (id === "archivio") {
    return (
      <div aria-hidden="true" className="flex h-20 w-full overflow-hidden rounded-md border border-[#d8d0c0] bg-[#f4efe4]">
        <div className="flex w-11 shrink-0 flex-col gap-1.5 border-r border-[#d8d0c0] bg-[#ebe4d6] p-2">
          <span className="h-2 w-5 rounded-[2px] bg-[#2a2520]" />
          <span className="h-1.5 w-full rounded-[2px] bg-[#a84b32]" />
          <span className="h-1.5 w-4/5 rounded-[2px] bg-[#bdb3a1]" />
          <span className="h-1.5 w-3/5 rounded-[2px] bg-[#bdb3a1]" />
        </div>
        <div className="flex flex-1 flex-col justify-between p-2.5">
          <div className="space-y-1">
            <div className="h-2 w-1/2 rounded-[1px] bg-[#2a2520]" />
            <div className="h-px w-full bg-[#d8d0c0]" />
          </div>
          <div className="space-y-1.5">
            <div className="h-2.5 rounded-[2px] border border-[#dcd4c3] bg-[#faf7f0]" />
            <div className="h-2.5 rounded-[2px] border border-[#dcd4c3] bg-[#faf7f0]" />
          </div>
        </div>
      </div>
    );
  }
  if (id === "console") {
    return (
      <div aria-hidden="true" className="flex h-20 w-full flex-col overflow-hidden rounded-md border border-[#2a2f38] bg-[#111316]">
        <div className="flex h-5 items-center justify-between border-b border-[#252a32] bg-[#181b20] px-2.5">
          <div className="flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            <span className="h-1.5 w-1.5 rounded-full bg-amber-400 shadow-[0_0_6px_#f59e0b]" />
            <span className="h-1.5 w-1.5 rounded-full bg-zinc-600" />
          </div>
          <span className="h-1 w-8 rounded-full bg-amber-500/80" />
        </div>
        <div className="flex flex-1 flex-col justify-center gap-1.5 p-2.5">
          <div className="flex h-3 items-center gap-1.5 rounded-[2px] border border-[#262b33] bg-[#171a20] px-1.5">
            <span className="h-1 w-1 rounded-full bg-amber-400" />
            <span className="h-1 w-10 rounded-full bg-zinc-500" />
          </div>
          <div className="flex h-3 items-center gap-1.5 rounded-[2px] border border-[#262b33] bg-[#171a20] px-1.5">
            <span className="h-1 w-1 rounded-full bg-emerald-400" />
            <span className="h-1 w-14 rounded-full bg-zinc-600" />
          </div>
        </div>
      </div>
    );
  }
  return (
    <div aria-hidden="true" className="relative flex h-20 w-full flex-col justify-between overflow-hidden rounded-md border border-white/15 bg-[#0d1018] p-2">
      <span className="pointer-events-none absolute -top-3 -left-3 h-14 w-14 rounded-full bg-indigo-500/40 blur-md" />
      <span className="pointer-events-none absolute -right-2 -bottom-4 h-14 w-14 rounded-full bg-teal-400/30 blur-md" />
      <div className="relative flex h-4 items-center justify-between rounded-full border border-white/15 bg-white/10 px-2 backdrop-blur-xs">
        <span className="h-1.5 w-6 rounded-full bg-white/60" />
        <div className="flex gap-1">
          <span className="h-1 w-3 rounded-full bg-indigo-300/80" />
          <span className="h-1 w-3 rounded-full bg-white/30" />
        </div>
      </div>
      <div className="relative h-6 rounded-md border border-white/12 bg-white/8" />
      <div className="relative mx-auto h-2.5 w-3/4 rounded-full border border-white/15 bg-white/10" />
    </div>
  );
}

/** System › Aspetto: the interface theme (this browser only, applied at once). */
export function useMenuBarPlayback() {
  const root = document.documentElement;
  const [value, setValue] = useState(root.dataset.menuBarPlayback);
  useEffect(() => {
    const sync = () => setValue(root.dataset.menuBarPlayback);
    const observer = new MutationObserver(sync);
    observer.observe(root, { attributes: true, attributeFilter: ["data-menu-bar-playback"] });
    sync();
    return () => observer.disconnect();
  }, [root]);
  return value;
}

export function AppearanceSection() {
  const menuBar = useMenuBarPlayback();
  const t = useT();
  const [theme, setTheme] = useTheme();
  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = THEMES[(index + step + THEMES.length) % THEMES.length]!;
    setTheme(next);
    const group = e.currentTarget.closest('[role="radiogroup"]');
    group?.querySelector<HTMLButtonElement>(`[data-theme-card="${next}"]`)?.focus();
  };
  return (
    <SectionShell testId="section-appearance" title={t("settingsNav.appearance")} intro={t("settingsSec.appearanceIntro")} effect={t("settingsSec.appearanceEffect")}>
      <div className="card space-y-3 p-4" data-testid="appearance-settings">
        <div className="text-sm font-medium">{t("settings.interfaceTheme")}</div>
        <div role="radiogroup" aria-label={t("settings.interfaceTheme")} className="grid gap-3 sm:grid-cols-2">
          {THEMES.map((id, index) => {
            const active = theme === id;
            const copy = THEME_COPY[id];
            return (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={active}
                data-testid={`theme-option-${id}`}
                data-theme-card={id}
                onClick={() => setTheme(id)}
                onKeyDown={(e) => onKeyDown(e, index)}
                className={`flex flex-col gap-2.5 rounded-lg border p-3 text-left transition ${
                  active
                    ? "border-indigo-500 bg-indigo-50/40 ring-2 ring-indigo-500/20 dark:border-indigo-400 dark:bg-indigo-950/30"
                    : "border-zinc-200 hover:border-zinc-300 hover:bg-zinc-50/60 dark:border-zinc-800 dark:hover:border-zinc-700 dark:hover:bg-zinc-900/60"
                }`}
              >
                <ThemePreview id={id} />
                <div className="space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold">{t(copy.name)}</span>
                    {active && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                        <Check size={12} aria-hidden />
                        {t("theme.active")}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-zinc-500 dark:text-zinc-400">{t(copy.desc)}</p>
                </div>
              </button>
            );
          })}
        </div>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.themeHint")}</p>
      </div>
      {menuBar !== undefined && <label className="card flex items-center gap-2 p-4 text-sm">
        <input type="checkbox" data-menu-bar-toggle="" checked={menuBar === "on"} readOnly />
        {t("settings.menuBarPlayback")}
      </label>}
      <DiscoverySettings />
    </SectionShell>
  );
}

function ExperimentalForm({ saved, metadata, covers }: { saved: boolean; metadata: boolean; covers: boolean }) {
  const t = useT();
  const [enabled, setEnabled] = useState(saved);
  const [useMetadata, setMetadata] = useState(metadata);
  const [useCovers, setCovers] = useState(covers);
  const reset = () => { setEnabled(saved); setMetadata(metadata); setCovers(covers); };
  useEffect(reset, [saved, metadata, covers]);
  const save = useGeneralForm({
    id: "general:experimental",
    label: t("settingsNav.experimental"),
    dirty: enabled !== saved || metadata !== useMetadata || covers !== useCovers,
    valid: true,
    body: () => ({ accuraterip_enabled: enabled, itunes_metadata: useMetadata, itunes_covers: useCovers }),
    reset,
  });
  return (
    <div className="space-y-3">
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
      <fieldset className="card space-y-3 p-4" disabled={save.isPending} aria-describedby="itunes-terms">
        <legend className="px-1 text-sm font-medium">{t("settingsSec.itunes")}</legend>
        <div id="itunes-terms" className="text-sm">
          {t("settingsSec.itunesHelp")}{" "}
          <a className="link" href="https://performance-partners.apple.com/resources/documentation/itunes-store-web-service-search-api" target="_blank" rel="noopener noreferrer">{t("settingsSec.itunesTerms")}</a>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={useMetadata} onChange={e => setMetadata(e.target.checked)} data-testid="itunes-metadata" />
          {t("settingsSec.itunesMetadata")}
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={useCovers} onChange={e => setCovers(e.target.checked)} data-testid="itunes-covers" />
          {t("settingsSec.itunesCovers")}
        </label>
      </fieldset>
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
      {query.error ? <Alert tone="error">{query.error.message}</Alert> : query.data ? <ExperimentalForm metadata={!!query.data.itunes_metadata} covers={!!query.data.itunes_covers} saved={query.data.accuraterip_enabled === true} /> : <Loading />}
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

import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ArchiveSection, ChecksSection, FormatsSection, HistorySection, OnlineSection, PurchasesSection, RecognitionSection, SourceSection, TagsSection } from "../components/GeneralSections";
import { AutoModeSection } from "../components/AutoModeTable";
import { BackupSettingsPanel } from "../components/BackupSettings";
import { EncoderProfilesSection, ExportProfilesSection, FileNamesSection } from "../components/ExportSettings";
import { HooksSettingsPanel } from "../components/HooksSettings";
import { MediaServerSettingsPanel } from "../components/MediaServerSettings";
import { NotificationSettingsPanel } from "../components/NotificationSettings";
import { RulesSection } from "../components/ProviderSettings";
import { SectionShell, SettingsLink, SettingsNavProvider, useSettingsNav, type SettingsNav } from "../components/SettingsShell";
import { EqSection } from "../components/EqPresets";
import { SettingsFilePanel } from "../components/SettingsFile";
import { SettingsGuard } from "../components/SettingsSaveBar";
import { SubsonicSection } from "../components/SubsonicSettings";
import { ExperimentalSection, InfoSection, LanguageSection } from "../components/SystemSettings";
import { PageHeader } from "../components/ui/PageHeader";
import { usePersistentState } from "../hooks/usePersistentState";
import { useLeave } from "../hooks/useUnsaved";
import { useT } from "../i18n";
import { FIRST, GROUPS, GROUP_LABEL, SECTIONS, SECTION_LABEL, type SectionId, type SettingsGroup, type SettingsTarget, resolveTarget, targetKey } from "./settingsSections";

export { settingsTabOf } from "./settingsSections";

const muted = "text-xs text-zinc-500 dark:text-zinc-400";

function BackupSection() {
  const t = useT();
  const { go } = useSettingsNav();
  return (
    <SectionShell
      testId="section-backup"
      title={t("settingsNav.backup")}
      intro={t("settingsSec.backupIntro")}
      effect={t.rich("settingsSec.backupEffect", { link: <SettingsLink group="system" section="transfer">{t("settingsNav.transfer")}</SettingsLink> })}
    >
      <BackupSettingsPanel onOpenImport={() => go({ group: "system", section: "transfer" })} />
    </SectionShell>
  );
}

function Section({ id }: { id: SectionId }): ReactNode {
  const t = useT();
  const exportLink = <Link to="/export" className="link">{t("common.export")}</Link>;
  switch (id) {
    case "rules":
      return <RulesSection />;
    case "recognition":
      return <RecognitionSection />;
    case "source":
      return <SourceSection />;
    case "tags":
      return <TagsSection />;
    case "formats":
      return <FormatsSection />;
    case "checks":
      return <ChecksSection />;
    case "online":
      return <OnlineSection />;
    case "profiles":
      return <ExportProfilesSection />;
    case "encoders":
      return <EncoderProfilesSection />;
    case "names":
      return <FileNamesSection />;
    case "history":
      return <HistorySection />;
    case "archive":
      return <ArchiveSection />;
    case "purchases":
      return <PurchasesSection />;
    case "auto":
      return <AutoModeSection />;
    case "notifications":
      return (
        <SectionShell testId="section-notifications" title={t("settingsNav.notifications")} intro={t("settingsSec.notificationsIntro")} effect={t.rich("settingsSec.notificationsEffect", { link: exportLink })}>
          <p className={muted}>{t("settings.flacflowCanNotify")}</p>
          <NotificationSettingsPanel />
        </SectionShell>
      );
    case "media":
      return (
        <SectionShell testId="section-media" title={t("common.mediaServer")} intro={t("settingsSec.mediaIntro")} effect={t.rich("settingsSec.mediaEffect", { link: exportLink })}>
          <p className={muted}>{t("settings.afterASuccessful")}</p>
          <MediaServerSettingsPanel />
        </SectionShell>
      );
    case "hooks":
      return (
        <SectionShell testId="section-hooks" title={t("hooks.title")} intro={t("settingsSec.hooksIntro")} effect={t.rich("settingsSec.hooksEffect", { link: exportLink })}>
          <HooksSettingsPanel />
        </SectionShell>
      );
    case "language":
      return <LanguageSection />;
    case "equalizer":
      return <EqSection />;
    case "backup":
      return <BackupSection />;
    case "transfer":
      return (
        <SectionShell
          testId="section-transfer"
          title={t("settingsNav.transfer")}
          intro={t("settingsSec.transferIntro")}
          effect={t.rich("settingsSec.transferEffect", { link: <SettingsLink group="system" section="backup">{t("settingsNav.backup")}</SettingsLink> })}
        >
          <SettingsFilePanel />
        </SectionShell>
      );
    case "subsonic":
      return <SubsonicSection />;
    case "experimental":
      return <ExperimentalSection />;
    case "info":
      return <InfoSection />;
  }
}

/** Left navigation grouped by phase; on narrow screens a select at the top. */
function SettingsNavigation({ target, onGo }: { target: SettingsTarget; onGo: (t: SettingsTarget) => void }) {
  const t = useT();
  return (
    <>
      <nav aria-label={t("settings.settingsSections")} className="card hidden h-fit space-y-3 p-3 md:sticky md:top-4 md:block" data-testid="settings-nav">
        {GROUPS.map((g) => (
          <div key={g} data-testid={`settings-nav-group-${g}`}>
            <div className="px-2 pb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t(GROUP_LABEL[g])}</div>
            <ul className="space-y-0.5">
              {SECTIONS[g].map((s) => {
                const active = target.group === g && target.section === s;
                return (
                  <li key={s}>
                    <button
                      type="button"
                      aria-current={active ? "page" : undefined}
                      data-testid={`settings-nav-${g}-${s}`}
                      onClick={() => onGo({ group: g, section: s } as SettingsTarget)}
                      className={`block w-full rounded-md px-2 py-1.5 text-left text-sm ${
                        active ? "bg-indigo-50 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "hover:bg-zinc-100 dark:hover:bg-zinc-800"
                      }`}
                    >
                      {t(SECTION_LABEL[s])}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <select
        className="select md:hidden"
        aria-label={t("settings.settingsSections")}
        data-testid="settings-nav-select"
        value={targetKey(target)}
        onChange={(e) => {
          const r = resolveTarget(e.target.value);
          if (r) onGo(r);
        }}
      >
        {GROUPS.map((g: SettingsGroup) => (
          <optgroup key={g} label={t(GROUP_LABEL[g])}>
            {SECTIONS[g].map((s) => (
              <option key={s} value={`${g}#${s}`}>
                {t(SECTION_LABEL[s])}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </>
  );
}

type SettingsSearch = { tab?: string; section?: string; provider?: string };

function SettingsContent() {
  const t = useT();
  const [stored, setStored] = usePersistentState<string>("flacflow.settingsTab", targetKey(FIRST));
  // the stored choice may be one of the old tab names («general», «providers»…): it is mapped to a section
  const target = resolveTarget(stored) ?? FIRST;
  const [provider, setProvider] = useState<number | null>(null);
  const leave = useLeave();
  const navigate = useNavigate();
  const wanted = useSearch({ strict: false }) as SettingsSearch;

  const go = useCallback(
    (to: SettingsTarget, extra?: { provider?: number }) =>
      leave(() => {
        setStored(targetKey(to));
        setProvider(extra?.provider ?? null);
      }),
    [leave, setStored],
  );
  // deep links: ?tab=<group>&section=<id> (old tab names too) and ?provider=<id>; the URL is cleaned once read
  useEffect(() => {
    if (wanted.tab === undefined) return;
    const r = resolveTarget(wanted.tab, wanted.section);
    if (r) go(r, { provider: /^\d+$/.test(wanted.provider ?? "") ? Number(wanted.provider) : undefined });
    void navigate({ to: "/settings", search: {}, replace: true });
  }, [wanted.tab, wanted.section, wanted.provider, go, navigate]);

  const nav: SettingsNav = { go, provider };
  return (
    <SettingsNavProvider value={nav}>
      <div className="space-y-4">
        <PageHeader title={t("settings.settings")} subtitle={t("settingsNav.subtitle")} />
        <div className="grid gap-4 md:grid-cols-[14rem_minmax(0,1fr)]">
          <SettingsNavigation target={target} onGo={go} />
          <div className="min-w-0" data-testid="settings-content" data-section={targetKey(target)}>
            <Section id={target.section} />
          </div>
        </div>
      </div>
    </SettingsNavProvider>
  );
}

export function SettingsPage() {
  return (
    <SettingsGuard>
      <SettingsContent />
    </SettingsGuard>
  );
}

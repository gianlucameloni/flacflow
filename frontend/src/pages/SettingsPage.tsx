import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArchiveSection, PerformanceSection, ChecksSection, FormatsSection, HistorySection, OnlineSection, PurchasesSection, RecognitionSection, SourceSection, TagsSection } from "../components/GeneralSections";
import { AutoModeSection } from "../components/AutoModeTable";
import { BackupSettingsPanel } from "../components/BackupSettings";
import { EncoderProfilesSection, ExportProfilesSection, FileNamesSection } from "../components/ExportSettings";
import { HooksSettingsPanel } from "../components/HooksSettings";
import { MediaServerSettingsPanel } from "../components/MediaServerSettings";
import { NotificationSettingsPanel } from "../components/NotificationSettings";
import { RulesSection } from "../components/ProviderSettings";
import { SectionShell, SettingsLink, SettingsNavProvider, useSettingsNav, type SettingsNav } from "../components/SettingsShell";
import { DiscoverySettings } from "../components/DiscoverySettings";
import { ListeningPrivacy } from "../components/LibraryListening";
import { LastfmSettings } from "../components/LastfmSettings";
import { EqSection, PlaybackSection } from "../components/EqPresets";
import { SettingsFilePanel } from "../components/SettingsFile";
import { SettingsGuard } from "../components/SettingsSaveBar";
import { SubsonicSection } from "../components/SubsonicSettings";
import { useMenuBarPlayback, AppearanceSection, ExperimentalSection, InfoSection, LanguageSection } from "../components/SystemSettings";
import { PageHeader } from "../components/ui/PageHeader";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { FIRST, GROUPS, GROUP_LABEL, SECTIONS, SECTION_LABEL, type SectionId, type SettingsTarget, resolveTarget, targetKey } from "./settingsSections";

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
        <SectionShell testId="section-media" title={t("settingsNav.media")} intro={t("settingsSec.mediaIntro")} effect={t.rich("settingsSec.mediaEffect", { link: exportLink })}>
          <p className={muted}>{t("settings.afterASuccessful")}</p>
          <MediaServerSettingsPanel />
        </SectionShell>
      );
    case "hooks":
      return (
        <SectionShell testId="section-hooks" title={t("settingsNav.hooks")} intro={t("settingsSec.hooksIntro")} effect={t.rich("settingsSec.hooksEffect", { link: exportLink })}>
          <HooksSettingsPanel />
        </SectionShell>
      );
    case "language":
      return <LanguageSection />;
    case "appearance":
      return <AppearanceSection />;
    case "performance":
      return <PerformanceSection />;
    case "home":
      return <SectionShell testId="section-home" title={t("settingsNav.home")} intro={t("settingsSec.homeIntro")} effect={t("settingsSec.appearanceEffect")}>
        <DiscoverySettings />
      </SectionShell>;
    case "privacy":
      return <SectionShell testId="section-privacy" title={t("settingsNav.privacy")} intro={t("settingsSec.privacyIntro")} effect={t("settingsSec.privacyEffect")}>
        <div className="card p-4"><ListeningPrivacy /></div>
      </SectionShell>;
    case "lastfm":
      return <SectionShell testId="section-lastfm" title={t("settingsNav.lastfm")} intro={t("settingsSec.lastfmIntro")} effect={t("settingsSec.lastfmEffect")}>
        <LastfmSettings />
      </SectionShell>;
    case "playback":
      return <PlaybackSection />;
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

// Only index public labels and keywords, never the values of settings.
const keywords: Partial<Record<SectionId, import("../i18n").MessageKey>> = {
  rules: "settingsSearch.rules",
  tags: "settingsSearch.tags",
  recognition: "settingsSearch.recognition",
  source: "settingsSearch.source",
  formats: "settingsSearch.formats",
  checks: "settingsSearch.checks",
  online: "settingsSearch.online",
  profiles: "settingsSearch.profiles",
  encoders: "settingsSearch.encoders",
  notifications: "settingsSearch.notifications",
  media: "settingsSearch.media",
  hooks: "settingsSearch.hooks",
  appearance: "settingsSearch.appearance",
  playback: "settingsSearch.playback",
  home: "settingsSearch.home",
  performance: "settingsSearch.performance",
  privacy: "settingsSearch.privacy",
  lastfm: "settingsSearch.lastfm",
  equalizer: "settingsSearch.equalizer",
  transfer: "settingsSearch.transfer",
  experimental: "settingsSearch.experimental",
};

/** Left navigation grouped by phase; on narrow screens a select at the top. */
function SettingsNavigation({ target, onGo }: { target: SettingsTarget; onGo: (t: SettingsTarget) => void }) {
  const t = useT();
  const menuBar = useMenuBarPlayback();
  const [filter, setFilter] = useState("");

  const nav = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const node = nav.current;
    if (!node) return;
    // The title occupies space above the sidebar until it sticks to the header.
    const measure = () => node.style.setProperty("--nav-top", `${node.getBoundingClientRect().top}px`);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    window.addEventListener("scroll", measure, { passive: true });
    window.addEventListener("resize", measure);
    return () => {
      observer.disconnect();
      window.removeEventListener("scroll", measure);
      window.removeEventListener("resize", measure);
    };
  }, []);
  const terms = filter.trim().toLocaleLowerCase().split(/\s+/);
  const groups = GROUPS.map((group) => ({
    group, sections: SECTIONS[group].filter((s) => {
      const extra = keywords[s];
      const native = s === "appearance" && menuBar !== undefined ? t("settings.menuBarPlayback") : "";
      const label = `${native} ${t(GROUP_LABEL[group])} ${t(SECTION_LABEL[s])} ${extra ? t(extra) : ""}`.toLocaleLowerCase();
      return terms.every((term) => label.includes(term));
    }),
  })).filter((g) => g.sections.length);
  const selected = groups.some(group => group.sections.includes(target.section));
  const search = <input type="search" className="input w-full shrink-0" aria-label={t("ui.searchSettings")}
    placeholder={t("ui.searchSettings")} value={filter} onChange={event => setFilter(event.target.value)} />;
  return (
    <>
      <nav ref={nav} aria-label={t("settings.settingsSections")} className="ff-settings-nav card hidden h-fit flex-col gap-3 p-3 md:sticky md:top-[calc(var(--header-h)+1rem)] md:flex md:max-h-[calc(100dvh-var(--nav-top)-var(--player-h,0px)-1rem)]" data-testid="settings-nav">
        {search}
        <div data-settings-list className="min-h-0 space-y-3 overflow-y-auto">
          {!groups.length && <p role="status" className="text-sm">{t("commands.empty")}</p>}
          {groups.map(({ group: g, sections }) => (
            <div key={g} data-testid={`settings-nav-group-${g}`}>
              <div className="px-2 pb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t(GROUP_LABEL[g])}</div>
              <ul className="space-y-0.5">
                {sections.map((s) => {
                  const active = target.group === g && target.section === s;
                  return (
                    <li key={s}>
                      <button
                        type="button"
                        aria-current={active ? "page" : undefined}
                        data-testid={`settings-nav-${g}-${s}`}
                        onClick={() => onGo({ group: g, section: s } as SettingsTarget)}
                        className={`block w-full rounded-(--radius-control) px-2 py-1.5 text-left text-sm ${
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
        </div>
      </nav>
      <div className="grid min-w-0 gap-2 md:hidden">
        {search}
        <select
          className="select min-w-0"
          disabled={!groups.length}
          aria-label={t("settings.settingsSections")}
          data-testid="settings-nav-select"
          value={selected ? targetKey(target) : ""}
          onChange={(e) => {
            const r = resolveTarget(e.target.value);
            if (r) onGo(r);
          }}
        >
          {!selected && <option value="" disabled>{t(groups.length ? "settings.settingsSections" : "commands.empty")}</option>}
          {groups.map(({ group: g, sections }) => (
            <optgroup key={g} label={t(GROUP_LABEL[g])}>
              {sections.map((s) => (
                <option key={s} value={`${g}#${s}`}>
                  {t(SECTION_LABEL[s])}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </div>
    </>
  );
}

type SettingsSearch = { tab?: string; section?: string; provider?: string };

function SettingsContent() {
  const t = useT();
  const [stored, setStored] = usePersistentState<string>("flacflow.settingsTab", targetKey(FIRST));
  // the stored choice may be one of the old tab names («general», «providers»…): it is mapped to a section

  const navigate = useNavigate();
  const wanted = useSearch({ strict: false }) as SettingsSearch;

  const target = resolveTarget(wanted.tab, wanted.section) ?? resolveTarget(stored) ?? FIRST;
  const provider = /^\d+$/.test(wanted.provider ?? "") ? Number(wanted.provider) : null;
  const key = targetKey(target);
  useEffect(() => {
    if (key !== stored) setStored(key);
  }, [key, stored, setStored]);

  // The router's SettingsGuard protects URL changes and browser history alike.
  const go = useCallback((to: SettingsTarget, extra?: { provider?: number }) => {
    void navigate({ to: "/settings", search: {
      tab: to.group, section: to.section,
      ...(extra?.provider != null ? { provider: String(extra.provider) } : {}),
    } });
  }, [navigate]);

  const nav: SettingsNav = { go, provider };
  return (
    <SettingsNavProvider value={nav}>
      <div className="space-y-4">
        <PageHeader title={t("settings.settings")} subtitle={t("settingsNav.subtitle")} />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-[14rem_minmax(0,1fr)]">
          <SettingsNavigation target={target} onGo={go} />
          <div className="min-w-0 wrap-anywhere ff-settings-content" data-testid="settings-content" data-section={targetKey(target)}>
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

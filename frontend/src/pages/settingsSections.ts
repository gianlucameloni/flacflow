import type { MessageKey, TFn } from "../i18n";

/**
 * Settings by workflow phase (DESIGN 18.14): group preferences by task. Every section is deep-linkable as `?tab=<group>&section=<id>`.
 */
export const GROUPS = ["albums", "export", "cleanup", "library", "automation", "system"] as const;
export type SettingsGroup = (typeof GROUPS)[number];

export const SECTIONS = {
  albums: ["source", "recognition", "rules", "tags", "formats", "checks", "online"],
  export: ["profiles", "encoders", "names", "history"],
  cleanup: ["archive"],
  library: ["home", "playback", "equalizer", "listeners", "privacy", "lastfm", "subsonic"],
  automation: ["purchases", "auto", "notifications", "media", "hooks"],
  system: ["language", "appearance", "performance", "backup", "transfer", "experimental", "info"],
} as const satisfies Record<SettingsGroup, readonly string[]>;

export type SectionId = (typeof SECTIONS)[SettingsGroup][number];
export interface SettingsTarget {
  group: SettingsGroup;
  section: SectionId;
}

export const GROUP_LABEL: Record<SettingsGroup, MessageKey> = {
  albums: "settingsNav.groupAlbums",
  export: "settingsNav.groupExport",
  cleanup: "settingsNav.groupCleanup",
  library: "nav.library",
  automation: "settingsNav.groupAutomation",
  system: "settingsNav.groupSystem",
};

export const SECTION_LABEL: Record<SectionId, MessageKey> = {
  rules: "settingsNav.rules",
  tags: "settingsNav.tags",
  recognition: "settingsNav.recognition",
  source: "settingsNav.source",
  formats: "settingsNav.formats",
  checks: "settingsNav.checks",
  online: "settingsNav.online",
  profiles: "settingsNav.profiles",
  encoders: "settingsNav.encoders",
  names: "settingsNav.names",
  history: "settingsNav.history",
  archive: "settingsNav.archive",
  purchases: "settingsNav.purchases",
  auto: "settingsNav.auto",
  notifications: "settingsNav.notifications",
  media: "settingsNav.media",
  hooks: "settingsNav.hooks",
  language: "settingsNav.language",
  appearance: "settingsNav.appearance",
  home: "settingsNav.home",
  playback: "settingsNav.playback",
  equalizer: "settingsNav.equalizer",
  listeners: "settingsNav.listeners",
  privacy: "settingsNav.privacy",
  lastfm: "settingsNav.lastfm",
  performance: "settingsNav.performance",
  backup: "settingsNav.backup",
  transfer: "settingsNav.transfer",
  subsonic: "settingsNav.subsonic",
  experimental: "settingsNav.experimental",
  info: "settingsNav.info",
};

/** Map legacy tab names to their current sections. */
const ALIASES: Record<string, SettingsTarget> = {
  fields: { group: "albums", section: "tags" }, // the album fields are the album-wide tags of the schema
  providers: { group: "albums", section: "rules" },
  provider: { group: "albums", section: "rules" },
  general: { group: "albums", section: "source" },
  template: { group: "export", section: "profiles" },
  notifications: { group: "automation", section: "notifications" },
  media: { group: "automation", section: "media" },
  "media-servers": { group: "automation", section: "media" },
  "after-export": { group: "automation", section: "media" },
  hooks: { group: "automation", section: "hooks" },
  backup: { group: "system", section: "backup" },
  file: { group: "system", section: "backup" },
  import: { group: "system", section: "backup" },
  "import-export": { group: "system", section: "backup" },
  theme: { group: "system", section: "appearance" },
  appearance: { group: "system", section: "appearance" },
};

const isGroup = (v: unknown): v is SettingsGroup => typeof v === "string" && (GROUPS as readonly string[]).includes(v);
export const sectionsOf = (g: SettingsGroup): readonly SectionId[] => SECTIONS[g];
const isSectionOf = (g: SettingsGroup, v: unknown): v is SectionId => typeof v === "string" && (SECTIONS[g] as readonly string[]).includes(v);

export const FIRST: SettingsTarget = { group: "albums", section: "rules" };

/** `group#section` as stored in localStorage and used in links. */
export const targetKey = (t: SettingsTarget) => `${t.group}#${t.section}`;

/**
 * Resolves what the URL (`?tab=&section=`) or the stored value asks for: a group with an optional section, or an old
 * tab name. Null when nothing recognisable was given.
 */
export function resolveTarget(tab: unknown, section?: unknown): SettingsTarget | null {
  if (typeof tab !== "string") return null;
  if (tab.includes("#")) {
    const [g, s] = tab.split("#");
    return resolveTarget(g, s);
  }
  if (tab === "albums" && section === "fields") return { group: "albums", section: "tags" };
  if (tab === "system" && (section === "equalizer" || section === "subsonic")) return { group: "library", section };
  if (tab === "albums" && !section) return FIRST;
  if (isGroup(tab)) {
    // export used to be a tab of its own: «?tab=export» keeps its meaning (the profiles)
    return { group: tab, section: isSectionOf(tab, section) ? section : SECTIONS[tab][0] };
  }
  const a = ALIASES[tab];
  if (!a) return null;
  return isSectionOf(a.group, section) ? { group: a.group, section } : a;
}

/** Kept for callers that only need to know whether a stored tab value is understood. */
export const settingsTabOf = (v: unknown): SettingsTarget | null => resolveTarget(v);

// Only index public labels and keywords, never the values of settings.
const keywords: Partial<Record<SectionId, MessageKey>> = {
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
  listeners: "settingsSearch.listeners",
  privacy: "settingsSearch.privacy",
  lastfm: "settingsSearch.lastfm",
  equalizer: "settingsSearch.equalizer",
  transfer: "settingsSearch.transfer",
  experimental: "settingsSearch.experimental",
};

export function searchText(text: string) {
  return text.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
}

export function settingsMatcher(t: TFn, query: string) {
  const terms = searchText(query).trim().split(/\s+/);
  return (group: SettingsGroup, section: SectionId) => {
    if (!terms[0]) return true;
    const extra = keywords[section];
    const native = section === "appearance" && document.documentElement.dataset.menuBarPlayback !== undefined;
    const text = searchText([
      t("nav.settings"), t(GROUP_LABEL[group]), t(SECTION_LABEL[section]),
      extra ? t(extra) : "", native ? t("settings.menuBarPlayback") : "",
    ].join(" "));
    return terms.every(term => text.includes(term));
  };
}

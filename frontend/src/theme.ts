import { useSyncExternalStore } from "react";

export const THEMES = ["default", "archivio", "console", "vetro"] as const;
export type ThemeId = (typeof THEMES)[number];

export const THEME_STORAGE_KEY = "flacflow.theme";

const DEFAULT_AMBIENT: readonly [string, string] = ["#2d478e", "#141d3d"];

const AMBIENT_PALETTE: readonly (readonly [string, string])[] = [
  ["#2d478e", "#141d3d"],
  ["#1f5c6b", "#0f2834"],
  ["#6e2c44", "#2a1220"],
  ["#5c4028", "#231910"],
  ["#3e3278", "#1a1536"],
  ["#245947", "#0f271f"],
  ["#274f7d", "#11223a"],
  ["#6b382a", "#291511"],
];

let activeTheme: ThemeId | null = null;
const listeners = new Set<() => void>();

function browserStorage(): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function defaultRoot(): HTMLElement | null {
  return typeof document !== "undefined" ? document.documentElement : null;
}

function emitThemeChange(): void {
  for (const listener of listeners) {
    listener();
  }
}

function onStorage(event: StorageEvent): void {
  if (event.key !== null && event.key !== THEME_STORAGE_KEY) return;
  const next = readTheme();
  activeTheme = next;
  applyTheme(next);
  emitThemeChange();
}

export function isThemeId(value: unknown): value is ThemeId {
  return typeof value === "string" && (THEMES as readonly string[]).includes(value);
}

export function readTheme(storage?: Pick<Storage, "getItem"> | null): ThemeId {
  const store = storage === undefined ? browserStorage() : storage;
  if (!store) return "default";
  try {
    const raw = store.getItem(THEME_STORAGE_KEY);
    return isThemeId(raw) ? raw : "default";
  } catch {
    return "default";
  }
}

export function applyTheme(theme: ThemeId, root?: HTMLElement | null): void {
  const target = root === undefined ? defaultRoot() : root;
  if (!target) return;
  target.dataset.theme = isThemeId(theme) ? theme : "default";
}

export function setTheme(theme: ThemeId): void {
  if (!isThemeId(theme)) return;
  activeTheme = theme;
  const store = browserStorage();
  if (store) {
    try {
      store.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage errors (private mode, quota exceeded) and keep the theme active in memory.
    }
  }
  applyTheme(theme);
  emitThemeChange();
}

export function subscribeTheme(fn: () => void): () => void {
  listeners.add(fn);
  if (listeners.size === 1 && typeof window !== "undefined") {
    window.addEventListener("storage", onStorage);
  }
  return () => {
    listeners.delete(fn);
    if (listeners.size === 0 && typeof window !== "undefined") {
      window.removeEventListener("storage", onStorage);
    }
  };
}

function getThemeSnapshot(): ThemeId {
  if (activeTheme === null) {
    activeTheme = readTheme();
  }
  return activeTheme;
}

export function useTheme(): [ThemeId, (theme: ThemeId) => void] {
  const theme = useSyncExternalStore<ThemeId>(subscribeTheme, getThemeSnapshot, () => "default");
  return [theme, setTheme];
}

function ambientIndex(seed: number | string): number | null {
  if (typeof seed === "number") {
    if (!Number.isFinite(seed)) return null;
    return Math.abs(Math.trunc(seed)) % AMBIENT_PALETTE.length;
  }
  let hash = 2166136261;
  for (let i = 0; i < seed.length; i++) {
    hash ^= seed.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) % AMBIENT_PALETTE.length;
}

export function setAmbientSeed(seed: number | string | null, root?: HTMLElement | null): void {
  const target = root === undefined ? defaultRoot() : root;
  if (!target) return;
  const index = seed == null ? null : ambientIndex(seed);
  const [primary, secondary] = index === null ? DEFAULT_AMBIENT : (AMBIENT_PALETTE[index] ?? DEFAULT_AMBIENT);
  target.style.setProperty("--ff-ambient-1", primary);
  target.style.setProperty("--ff-ambient-2", secondary);
}

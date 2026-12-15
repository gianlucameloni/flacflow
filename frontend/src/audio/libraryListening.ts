import { useSyncExternalStore } from "react";
import { isLibraryPlayItem, type PlayItem } from "./playQueue";

interface ListeningEntry {
  item: PlayItem;
  playedAt: string;
}

interface LibraryListening {
  version: 1;
  favorites: PlayItem[];
  historyEnabled: boolean;
  history: ListeningEntry[];
}

const KEY = "flacflow.library.listening";
const EMPTY: LibraryListening = { version: 1, favorites: [], historyEnabled: false, history: [] };
const listeners = new Set<() => void>();
let cached: LibraryListening = EMPTY;
let lastRaw: string | null = null;

function read(): LibraryListening {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw === lastRaw) return cached;
    lastRaw = raw;
    const value = JSON.parse(raw ?? "null") as LibraryListening | null;
    if (value?.version === 1) {
      cached = {
        version: 1,
        favorites: Array.isArray(value.favorites) ? value.favorites.filter(isLibraryPlayItem) : [],
        historyEnabled: value.historyEnabled === true,
        history: Array.isArray(value.history) ? value.history.filter((entry) => isLibraryPlayItem(entry?.item)
          && typeof entry.playedAt === "string" && Number.isFinite(Date.parse(entry.playedAt))) : [],
      };
    } else cached = EMPTY;
  } catch {
    cached = EMPTY;
  }
  return cached;
}

function write(change: (old: LibraryListening) => LibraryListening): boolean {
  try {
    const next = change(read());
    if (next === cached) return true;
    const raw = JSON.stringify(next);
    localStorage.setItem(KEY, raw);
    lastRaw = raw;
    cached = next;
  } catch {
    return false;
  }
  for (const listener of listeners) listener();
  return true;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  const storage = (event: StorageEvent) => { if (event.key === KEY || event.key === null) listener(); };
  window.addEventListener("storage", storage);
  return () => { listeners.delete(listener); window.removeEventListener("storage", storage); };
}

export const useLibraryListening = () => useSyncExternalStore(subscribe, read, () => EMPTY);
export const setListeningHistory = (historyEnabled: boolean) => write((value) => ({ ...value, historyEnabled }));
export const clearListeningHistory = () => write((value) => ({ ...value, history: [] }));

export function toggleLibraryFavorite(item: PlayItem): boolean {
  if (!isLibraryPlayItem(item)) return false;
  return write((old) => ({
    ...old,
    favorites: old.favorites.some((favorite) => favorite.libraryId === item.libraryId)
      ? old.favorites.filter((favorite) => favorite.libraryId !== item.libraryId)
      : [...old.favorites, item],
  }));
}

/** Record an actual playback start for an indexed track, at most once in the recent list. */
export function recordLibraryListening(item: PlayItem | undefined): boolean {
  if (!isLibraryPlayItem(item) || !read().historyEnabled) return false;
  return write((old) => ({
    ...old,
    history: [{ item, playedAt: new Date().toISOString() }, ...old.history.filter((entry) => entry.item.libraryId !== item.libraryId)].slice(0, 100),
  }));
}

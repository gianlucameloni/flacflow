import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { LibraryTrackAvailability } from "../api/types";
import { isLibraryPlayItem, type PlayItem } from "./playQueue";

export interface ManualLibraryPlaylist {
  id: string;
  type: "manual";
  name: string;
  items: PlayItem[];
}

const PLAYLISTS_KEY = "flacflow.library.playlists";
const BATCH_SIZE = 5000;
const EXPORT_BATCH_SIZE = 50000;
const nameKey = (name: string) => name.trim().normalize("NFKC").toLowerCase();
const trackIds = (items: readonly PlayItem[]) => items.filter(isLibraryPlayItem).map((item) => item.libraryId);

export function readLibraryPlaylists(): ManualLibraryPlaylist[] {
  try {
    const stored = JSON.parse(localStorage.getItem(PLAYLISTS_KEY) ?? "null") as {
      version: number; playlists: ManualLibraryPlaylist[];
    } | null;
    if (stored?.version !== 1 || !Array.isArray(stored.playlists)) return [];
    return stored.playlists.filter((playlist) => playlist?.type === "manual" && typeof playlist.id === "string"
      && typeof playlist.name === "string" && Array.isArray(playlist.items) && playlist.items.length > 0
      && playlist.items.every(isLibraryPlayItem));
  } catch {
    return [];
  }
}

export function writeLibraryPlaylists(playlists: ManualLibraryPlaylist[]): boolean {
  try {
    localStorage.setItem(PLAYLISTS_KEY, JSON.stringify({ version: 1, playlists }));
    return true;
  } catch {
    return false;
  }
}

export function findLibraryPlaylist(name: string, except?: string): ManualLibraryPlaylist | undefined {
  return readLibraryPlaylists().find((playlist) => playlist.id !== except && nameKey(playlist.name) === nameKey(name));
}

export function saveLibraryPlaylist(name: string, items: PlayItem[], replaceId?: string): ManualLibraryPlaylist | null {
  const trimmed = name.trim();
  if (!trimmed || !items.length || !items.every(isLibraryPlayItem)) return null;
  const all = readLibraryPlaylists();
  const matches = all.filter((playlist) => nameKey(playlist.name) === nameKey(trimmed));
  if (matches.length && !matches.some((playlist) => playlist.id === replaceId)) return null;
  if (replaceId && !matches.some((playlist) => playlist.id === replaceId)) return null;
  const playlist = { id: replaceId ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`, type: "manual", name: trimmed, items } as const;
  const next = replaceId ? all.map((old) => old.id === replaceId ? playlist : old) : [...all, playlist];
  return writeLibraryPlaylists(next) ? playlist : null;
}

export function renameLibraryPlaylist(id: string, name: string): boolean {
  const trimmed = name.trim();
  const all = readLibraryPlaylists();
  return !!trimmed && all.some((playlist) => playlist.id === id)
    && !all.some((playlist) => playlist.id !== id && nameKey(playlist.name) === nameKey(trimmed))
    && writeLibraryPlaylists(all.map((old) => old.id === id ? { ...old, name: trimmed } : old));
}

export function useLibraryAvailability(items: readonly PlayItem[]) {
  const ids = [...new Set(trackIds(items))].sort((a, b) => a - b);
  return useQuery({
    queryKey: ["library", "availability", ids],
    queryFn: async ({ signal }) => {
      const available: Record<number, LibraryTrackAvailability> = {};
      for (let index = 0; index < ids.length; index += BATCH_SIZE) {
        signal.throwIfAborted();
        Object.assign(available, await api.libraryTrackAvailability(ids.slice(index, index + BATCH_SIZE), signal));
      }
      return available;
    },
    enabled: ids.length > 0,
    staleTime: 0,
  });
}

export async function exportLibraryPlaylist(name: string, items: readonly PlayItem[]): Promise<{ exported: number; skipped: number }> {
  const ids = trackIds(items);
  let skipped = items.length - ids.length;
  const data = ["#EXTM3U\n"];
  for (let index = 0; index < ids.length; index += EXPORT_BATCH_SIZE) {
    const { contents, skipped: batchSkipped } = await api.libraryPlaylistM3u8(ids.slice(index, index + EXPORT_BATCH_SIZE));
    data.push(contents.slice("#EXTM3U\n".length));
    skipped += batchSkipped;
  }
  const exported = items.length - skipped;
  if (exported > 0) {
    const blob = new Blob(data, { type: "audio/x-mpegurl;charset=utf-8" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    // Replace filename separators and control characters without changing the saved playlist name.
    link.download = `${Array.from(name, (char) => char < " " || '<>:"/\\|?*'.includes(char) ? "_" : char).join("")}.m3u8`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  }
  return { exported, skipped };
}

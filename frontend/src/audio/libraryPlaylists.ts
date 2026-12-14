import { libraryAudioUrl, type PlayItem } from "./playQueue";

export interface ManualLibraryPlaylist {
  id: string;
  type: "manual";
  name: string;
  items: PlayItem[];
}

const PLAYLISTS_KEY = "flacflow.library.playlists";

export function readLibraryPlaylists(): ManualLibraryPlaylist[] {
  try {
    const stored = JSON.parse(localStorage.getItem(PLAYLISTS_KEY) ?? "null") as {
      version: number; playlists: ManualLibraryPlaylist[];
    } | null;
    if (stored?.version !== 1 || !Array.isArray(stored.playlists)) return [];
    return stored.playlists.filter((playlist) => playlist?.type === "manual" && typeof playlist.id === "string"
      && typeof playlist.name === "string" && Array.isArray(playlist.items) && playlist.items.length > 0
      && playlist.items.every((item) => Number.isSafeInteger(item?.libraryId) && item.libraryId! > 0
        && item.id === -item.libraryId! && item.audioUrl === libraryAudioUrl(item.libraryId!)));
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

export function saveLibraryPlaylist(name: string, items: PlayItem[]): ManualLibraryPlaylist | null {
  const trimmed = name.trim();
  if (!trimmed || !items.length || items.some((item) => !item.libraryId)) return null;
  const playlist = { id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, type: "manual", name: trimmed, items } as const;
  return writeLibraryPlaylists([...readLibraryPlaylists(), playlist]) ? playlist : null;
}

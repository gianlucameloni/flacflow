import type { Tags } from "../api/types";

export interface PlayItem {
  id: number;
  title: string;
  album: string;
  duration: number;
  artist?: string;
  coverUrl?: string;
  albumId?: number;
  disc?: number | null;
  track?: number | null;
  libraryId?: number;
  gainTags?: Tags;
  channels?: number;
  sampleRate?: number;
  format?: string;
  bitDepth?: number;
  sourcePeakDb?: number;
  preview?: { sourceFormat?: string; sourceSampleRate?: number; sourceBitDepth?: number; encoder?: string };
  size?: number;
  /** Explicit same-origin source for a track outside the workspace. */
  audioUrl?: string;
  /** Workspace source for an item that plays a different file, such as a staged export preview. */
  sourceTrackId?: number;
  previewKey?: string;
  corrupt?: boolean;
}

export type QueueEntry = { key: number; item: PlayItem };
export type ShuffleMode = "off" | "tracks" | "albums";
export type RepeatMode = "off" | "all" | "one";

export interface PlayQueue {
  entries: QueueEntry[];
  active: number;
  /** The insertion order while shuffled. */
  original?: number[];
}

interface LibraryPlayback {
  version: 1;
  queue: PlayQueue;
  time: number;
}

export const EMPTY_QUEUE: PlayQueue = { entries: [], active: -1 };
export const LIBRARY_SESSION_KEY = "flacflow.player.library.v1";
export const libraryAudioUrl = (id: number) => `api/library/tracks/${id}/audio`;
export const libraryCoverUrl = (id: number) => `api/library/albums/${id}/cover`;
let lastKey = Date.now();

export function isLibraryPlayItem(item: PlayItem | null | undefined): item is PlayItem & { libraryId: number } {
  const id = item?.libraryId;
  return typeof id === "number" && Number.isSafeInteger(id) && id > 0 && item?.id === -id
    && item.audioUrl === libraryAudioUrl(id) && typeof item.title === "string" && typeof item.album === "string"
    && Number.isFinite(item.duration) && item.duration >= 0;
}

export function queueEntries(items: readonly PlayItem[]): QueueEntry[] {
  return items.map((item) => ({ key: ++lastKey, item }));
}

function shuffled<T>(items: readonly T[]): T[] {
  const result = [...items];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j]!, result[i]!];
  }
  return result;
}

const discOrder = (a: QueueEntry, b: QueueEntry) => (a.item.disc || 1) - (b.item.disc || 1)
  || (a.item.track ?? Infinity) - (b.item.track ?? Infinity);

export function orderQueue(queue: PlayQueue, mode: ShuffleMode): PlayQueue {
  const { entries, active, original } = queue;
  if (entries.length === 0) return queue;
  const order = new Map((original ?? entries.map((entry) => entry.key)).map((key, index) => [key, index]));
  const ordered = [...entries].sort((a, b) => order.get(a.key)! - order.get(b.key)!);
  if (mode === "off") return { entries: ordered, active };
  const index = entries.findIndex((entry) => entry.key === active);
  const history = entries.slice(0, index + 1);
  const past = new Set(history.map((entry) => entry.key));
  const upcoming = ordered.filter((entry) => !past.has(entry.key));
  let after = upcoming;
  if (mode === "tracks") after = shuffled(upcoming);
  if (mode === "albums") {
    const groups = new Map<number, QueueEntry[]>();
    for (const entry of upcoming) {
      const album = entry.item.albumId ?? entry.key;
      const group = groups.get(album);
      if (group) group.push(entry);
      else groups.set(album, [entry]);
    }
    const album = entries[index]?.item.albumId;
    const remaining = album === undefined ? [] : groups.get(album) ?? [];
    if (album !== undefined) groups.delete(album);
    after = [...remaining.sort(discOrder), ...shuffled([...groups.values()]).flatMap((group) => group.sort(discOrder))];
  }
  return { entries: [...history, ...after], active, original: original ?? ordered.map((entry) => entry.key) };
}

export function insertQueue(queue: PlayQueue, items: QueueEntry[], next: boolean): PlayQueue {
  if (items.length === 0) return queue;
  if (queue.entries.length === 0) return { entries: items, active: items[0]!.key };
  const { active, entries, original } = queue;
  const index = next ? entries.findIndex((entry) => entry.key === active) + 1 : entries.length;
  const originalIndex = original && (next ? original.indexOf(active) + 1 : original.length);
  return {
    active,
    entries: [...entries.slice(0, index), ...items, ...entries.slice(index)],
    original: original && [...original.slice(0, originalIndex), ...items.map((entry) => entry.key), ...original.slice(originalIndex)],
  };
}

export function moveQueueEntry(queue: PlayQueue, key: number, offset: number): PlayQueue {
  const entries = [...queue.entries];
  const from = entries.findIndex((entry) => entry.key === key);
  const to = from + offset;
  if (from < 0 || !entries[to]) return queue;
  const anchor = entries[to]!.key;
  entries.splice(to, 0, ...entries.splice(from, 1));
  const original = queue.original?.filter((item) => item !== key);
  if (original) {
    const neighbor = original.indexOf(anchor);
    original.splice(neighbor + (offset > 0 ? 1 : 0), 0, key);
  }
  return { ...queue, entries, original };
}

export function readLibraryPlayback(): LibraryPlayback | null {
  try {
    const stored = JSON.parse(localStorage.getItem(LIBRARY_SESSION_KEY) ?? "null") as LibraryPlayback | null;
    if (!stored || stored.version !== 1 || !Number.isFinite(stored.time) || stored.time < 0) return null;
    const { entries, active, original } = stored.queue;
    if (!Array.isArray(entries) || !entries.length || !entries.every(({ key, item }) => Number.isSafeInteger(key)
      && isLibraryPlayItem(item))) return null;
    const keys = new Set(entries.map(({ key }) => key));
    if (keys.size !== entries.length || !keys.has(active)) return null;
    if (original && (!Array.isArray(original) || new Set(original).size !== keys.size || !original.every((key) => keys.has(key)))) return null;
    for (const { key } of entries) lastKey = Math.max(lastKey, key);
    return stored;
  } catch {
    return null;
  }
}

export function storeLibraryPlayback(queue: PlayQueue, time: number) {
  try {
    if (queue.entries.length) {
      const value: LibraryPlayback = { version: 1, queue, time };
      localStorage.setItem(LIBRARY_SESSION_KEY, JSON.stringify(value));
    } else localStorage.removeItem(LIBRARY_SESSION_KEY);
  } catch {
    // The running queue still works if browser storage is disabled or full.
  }
}

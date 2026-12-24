import { useSyncExternalStore } from "react";
import { api } from "../api/client";
import type { ListeningOptions, ListeningReport } from "../api/types";
import { isLibraryPlayItem, type PlayItem } from "./playQueue";

const excludedKey = "flacflow.library.excludeListening";
const localChange = "flacflow:shared-listening";
const reportInterval = 10;
const minimumSeconds = 0.25;
// Skipping through tracks or seeking should not announce each stop on Last.fm.
const announceAfter = 3;
const announceInterval = 30;
export const listeningOptionsKey = ["library", "listening-options"] as const;
export const listeningDataKey = ["library", "listening"] as const;

let privateMode = false;
export const privateListening = () => privateMode;
export function setPrivateListening(enabled: boolean) {
  privateMode = enabled;
  window.dispatchEvent(new Event(localChange));
}

export function browserExcluded() {
  try {
    return localStorage.getItem(excludedKey) === "1";
  } catch {
    return false;
  }
}

function subscribe(listener: () => void) {
  const storage = (event: StorageEvent) => { if (!event.key || event.key === excludedKey) listener(); };
  window.addEventListener(localChange, listener);
  window.addEventListener("storage", storage);
  return () => {
    window.removeEventListener(localChange, listener);
    window.removeEventListener("storage", storage);
  };
}

export const usePrivateListening = () => useSyncExternalStore(subscribe, privateListening, () => false);
export const useListeningExclusion = () => useSyncExternalStore(subscribe, browserExcluded, () => false);

export function setBrowserExcluded(excluded: boolean): boolean {
  try {
    if (excluded) localStorage.setItem(excludedKey, "1");
    else localStorage.removeItem(excludedKey);
  } catch {
    return false;
  }
  window.dispatchEvent(new Event(localChange));
  return true;
}

type Span = [start: number, end: number];

function mergeSpan(spans: Span[], start: number, end: number) {
  let index = 0;
  while (index < spans.length && spans[index]![1] < start - 0.02) index += 1;
  let next = index;
  while (next < spans.length && spans[next]![0] <= end + 0.02) {
    start = Math.min(start, spans[next]![0]);
    end = Math.max(end, spans[next]![1]);
    next += 1;
  }
  spans.splice(index, next - index, [start, end]);
}

function visitId() {
  // randomUUID is restricted to secure contexts. getRandomValues also works on local HTTP installs.
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6]! & 15) | 64;
  bytes[8] = (bytes[8]! & 63) | 128;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

type Visit = {
  report: ListeningReport;
  sent: number;
  spans: Span[];
  announceAt: number;
  announced?: number;
};

export function createListeningRecorder(policy: (profileId: number) => ListeningOptions | undefined, updated: () => void, selected: () => number = () => 1, onListener?: (id?: number) => void) {
  // Keep the listener even when recording is off or its settings are still loading.
  let owner: { track: number; profileId: number } | undefined;
  let visit: Visit | undefined;
  let previous: { at: number; clock: number } | undefined;

  function activeGeneration() {
    const current = owner && policy(owner.profileId);
    return current && (current.enabled || current.scrobbling) && !privateListening() && !browserExcluded() ? current.generation : undefined;
  }

  function flush(final = false) {
    const current = visit;
    if (!current || current.report.generation !== activeGeneration() || current.report.seconds < minimumSeconds) return;
    if (current.report.seconds <= current.sent || (!final && current.report.seconds - current.sent < reportInterval)) return;
    const body = { ...current.report };
    current.sent = body.seconds;
    void api.libraryListeningReport(body, owner?.profileId).then(updated).catch(() => {
      // A later cumulative report can catch up after network loss.
      if (current.sent === body.seconds) current.sent = 0;
    });
  }

  function announce(clock: number) {
    if (!visit || !owner || !policy(owner.profileId)?.scrobbling || visit.report.seconds < visit.announceAt) return;
    visit.announceAt = Infinity;
    if (visit.announced !== undefined && clock - visit.announced < announceInterval) return;
    visit.announced = clock;
    const { track_id, generation } = visit.report;
    // Last.fm shows this for the length of the track. A late retry would be wrong.
    void api.libraryNowPlaying({ track_id, generation }, owner.profileId).catch(() => undefined);
  }

  /** Announce again once playback resumes. */
  function interrupted() {
    previous = undefined;
    if (visit) visit.announceAt = visit.report.seconds + announceAfter;
  }

  return {
    sample(audio: Pick<HTMLAudioElement, "currentTime" | "duration" | "seeking" | "playbackRate">, item?: PlayItem, final = false) {
      if (isLibraryPlayItem(item) && owner?.track !== item.libraryId) {
        owner = { track: item.libraryId, profileId: selected() };
        onListener?.(owner.profileId);
      }
      const generation = activeGeneration();
      if (generation === undefined || !isLibraryPlayItem(item) || item.previewKey || item.sourceTrackId !== undefined) {
        visit = undefined;
        previous = undefined;
        return;
      }
      if (!visit || visit.report.track_id !== item.libraryId || visit.report.generation !== generation) {
        visit = {
          report: { id: visitId(), track_id: item.libraryId, started_at: Date.now(), generation, seconds: 0, coverage: 0 },
          sent: 0, spans: [], announceAt: announceAfter,
        };
        previous = undefined;
      }
      const at = audio.currentTime;
      const clock = performance.now() / 1000;
      const rate = audio.playbackRate;
      if (previous && !audio.seeking && rate > 0) {
        const elapsed = clock - previous.clock;
        const advanced = at - previous.at;
        // An uninterrupted sample follows the media clock. A discontinuity starts a fresh interval.
        if (advanced > 0 && advanced <= elapsed * rate + 0.08 && elapsed > 0) {
          visit.report.seconds = Math.min(86_400, visit.report.seconds + Math.min(elapsed, advanced / rate));
          const duration = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : item.duration;
          if (duration > previous.at) {
            mergeSpan(visit.spans, previous.at, Math.min(at, duration));
            const covered = visit.spans.reduce((sum, [start, end]) => sum + end - start, 0);
            visit.report.coverage = Math.min(1, covered / duration);
          }
        }
      }
      if (final || audio.seeking) interrupted();
      else {
        previous = { at, clock };
        announce(clock);
      }
      flush(final);
    },
    suspend() {
      interrupted();
      flush(true);
    },
    finish() {
      previous = undefined;
      flush(true);
      if (owner) onListener?.();
      owner = undefined;
      visit = undefined;
    },
  };
}

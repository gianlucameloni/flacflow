import { useListeners } from "../audio/listeners";
import { eligible, Gapless } from "../audio/gapless";
import { PlayerSeek } from "./PlayerSeek";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChartNoAxesCombined, Ellipsis, ListMusic, ListOrdered, Pause, Play, Repeat2, SkipBack, SkipForward, SlidersHorizontal, X } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { LibraryAlbum, LibraryTrack, ListeningOptions, Tags, TrackRow } from "../api/types";
import type { EqSettings, ListenMode } from "../audio/equalizer";
import { recordLibraryListening } from "../audio/libraryListening";
import {
  EMPTY_QUEUE, insertQueue, libraryAudioUrl, libraryCoverUrl, moveQueueEntry, orderQueue, queueEntries,
  readLibraryPlayback, storeLibraryPlayback, type PlayItem, type PlayQueue, type QueueEntry, type RepeatMode, type ShuffleMode,
} from "../audio/playQueue";
import { replayGainTrackPeak, resolveReplayGain, type AppliedReplayGain, type ReplayGainMode } from "../audio/replayGain";
import { privateListening, createListeningRecorder, listeningDataKey, listeningOptionsKey } from "../audio/sharedListening";
import { useAbRepeat } from "../audio/useAbRepeat";
import { useMediaSession } from "../audio/useMediaSession";
import { usePlayerEqualizer } from "../audio/usePlayerEqualizer";
import { isTextEntry, lookup } from "../grid/tags";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { setAmbientSeed } from "../theme";
import { PlayerDetails } from "./PlayerDetails";
import { PlayerAnalysis, type AnalysisTab } from "./PlayerAnalysis";
import { PlayerLyrics } from "./PlayerLyrics";
import { PlayerRepeat } from "./PlayerRepeat";
import { toast } from "./Toast";

export type { PlayItem } from "../audio/playQueue";

/** Height of the player bar (px): the page keeps this much free at the bottom while it is visible. */
export const PLAYER_H = 48;

export const playItemAudioUrl = (item: PlayItem) => item.audioUrl ?? api.trackAudioUrl(item.id);
const audioIdentity = (item: PlayItem | null | undefined) => item ? playItemAudioUrl(item) : null;

export function toPlayItem(t: TrackRow, albumName?: string): PlayItem {
  const levels = t.analysis?.data?.levels;
  return {
    id: t.id,
    title: lookup(t.tags, "TITLE")?.[0] || t.filename,
    album: t.album_name ?? albumName ?? "",
    artist: lookup(t.tags, "ARTIST")?.join(", ") || t.album_artist || undefined,
    albumId: t.album_id,
    coverUrl: api.coverUrl(t.album_id, 320),
    gainTags: t.original_tags,
    duration: t.duration,
    channels: t.channels,
    sampleRate: t.sample_rate,
    format: t.lossy ? t.format_label : "FLAC",
    bitDepth: t.lossy ? undefined : t.bit_depth,
    sourcePeakDb: levels?.true_peak_db ?? levels?.peak_db ?? undefined,
    size: t.size,
    corrupt: t.integrity?.status === "corrupt",
  };
}

export const toLibraryPlayItem = (track: LibraryTrack, album: LibraryAlbum): PlayItem => ({
  id: -track.id, libraryId: track.id, albumId: album.id, title: track.title, artist: track.artist || album.artist,
  album: album.title, coverUrl: album.cover ? libraryCoverUrl(album.id) : undefined, duration: track.duration,
  disc: track.disc, track: track.track, channels: track.channels, size: track.size, sampleRate: track.sample_rate,
  audioUrl: libraryAudioUrl(track.id), format: track.format?.split(" ")[0],
  bitDepth: Number(track.format?.match(/\/(\d+) bit$/)?.[1]) || undefined,
});

/** The tracks of the album of `track`, in the order of `all`. */
export const albumQueue = (all: readonly TrackRow[], track: TrackRow, albumName?: string): PlayItem[] =>
  all.filter((t) => t.album_id === track.album_id).map((t) => toPlayItem(t, albumName));

interface PlayerState {
  trackListener?: number;
  prepareAudio: () => void;
  holdForComparison: (interrupt: () => void) => () => void;
  repeat: ReturnType<typeof useAbRepeat>["controls"];
  current: PlayItem | null;
  playing: boolean;
  hasPrev: boolean;
  hasNext: boolean;
  eqSettings: EqSettings;
  setEqSettings: (settings: EqSettings) => void;
  listenMode: ListenMode;
  setListenMode: (mode: ListenMode) => void;
  audioReady: boolean;
  audioUnavailable: boolean;
  sampleRate: number | null;
  monitorEq: ReturnType<typeof usePlayerEqualizer>["monitorEq"];
  monitorOutput: ReturnType<typeof usePlayerEqualizer>["monitorOutput"];
  appliedReplayGain: AppliedReplayGain;
  replayGainPeak: number | undefined;
  playbackRate: number;
  volume: number;
  setVolume: (volume: number) => void;
  queue: PlayQueue;
  playNow: (items: PlayItem[]) => void;
  playNext: (items: PlayItem[]) => void;
  append: (items: PlayItem[]) => void;
  playEntry: (key: number) => void;
  moveEntry: (key: number, offset: number) => void;
  removeEntry: (key: number) => void;
  shuffle: ShuffleMode;
  setShuffle: (mode: ShuffleMode) => void;
  repeatMode: RepeatMode;
  setRepeatMode: (mode: RepeatMode) => void;
  rememberQueue: boolean;
  setRememberQueue: (enabled: boolean) => void;
  gapless: boolean;
  setGapless: (enabled: boolean) => void;
  replayGain: ReplayGainMode;
  setReplayGain: (mode: ReplayGainMode) => void;
  hasLibraryQueue: boolean;
  restoreLibraryQueue: () => void;
  detailsOpen: boolean;
  openDetails: () => void;
  closeDetails: () => void;
  /** Toggle the current item, or play another item at `at` seconds when given. */
  play: (item: PlayItem, queue?: PlayItem[], at?: number) => void;
  toggle: () => void;
  seek: (sec: number) => void;
  next: () => void;
  prev: () => void;
  close: () => void;
  /** Live media clock for the spectrogram cursor. */
  now: () => number;
}
interface PlayerClock {
  time: number;
  duration: number;
}

const StateCtx = createContext<PlayerState | null>(null);
const ClockCtx = createContext<PlayerClock>({ time: 0, duration: 0 });

export function usePlayer(): PlayerState {
  const c = useContext(StateCtx);
  // i18n-ignore (developer error)
  if (!c) throw new Error("usePlayer outside PlayerProvider");
  return c;
}
export const usePlayerClock = (): PlayerClock => useContext(ClockCtx);

const replayGainKey = (id: number) => ["library", "replaygain", id];
const replayGainQuery = (id: number) => ({
  queryKey: replayGainKey(id), queryFn: ({ signal }: { signal: AbortSignal }) => api.libraryTrackReplayGain(id, signal),
  staleTime: Infinity, retry: false,
});

function clearMedia(element: HTMLAudioElement | null) {
  if (!element?.getAttribute("src")) return;
  element.pause();
  element.removeAttribute("src");
  element.load();
}

/** One player above the router. A second media element can prepare the next Library track. */
export function PlayerProvider({ children }: { children: ReactNode }) {
  const t = useT();
  const audio = useRef<HTMLAudioElement | null>(null);
  const standby = useRef<HTMLAudioElement | null>(null);
  const elements = useRef<HTMLAudioElement[]>([]);
  if (elements.current.length === 0 && typeof Audio !== "undefined") {
    audio.current = new Audio();
    standby.current = new Audio();
    elements.current = [audio.current, standby.current];
  }
  const { eqSettings, setEqSettings, listenMode, setListenMode, volume, setVolume, sampleRate,
    audioReady, audioUnavailable, resumeAudio, bufferOutput, setPlaybackGain, monitorOutput, monitorEq } = usePlayerEqualizer(audio);
  const [gapless, setGapless] = usePersistentState("flacflow.player.gapless", true);
  const buffered = useRef<Gapless | null>(null);
  const transport = useMemo(() => ({ get current() { return buffered.current ?? audio.current; } }), []);
  const { controls: repeat, beforeSeek, restartAtEnd } = useAbRepeat(transport);
  const { clear: clearRepeat } = repeat;
  const [rememberQueue, remember] = usePersistentState("flacflow.player.rememberQueue", true);
  const shouldRemember = useRef(rememberQueue);
  const [stored] = useState(() => rememberQueue ? readLibraryPlayback() : null);
  const restored = useRef(false);
  const library = useRef(stored);
  const [hasLibraryQueue, setHasLibraryQueue] = useState(!!stored);
  const [queue, updateQueue] = useState<PlayQueue>(EMPTY_QUEUE);
  const queueRef = useRef(queue);
  const [playing, setPlaying] = useState(false);
  const [clock, setClock] = useState<PlayerClock>({ time: 0, duration: 0 });
  const [detailsOpen, setDetailsOpen] = useState(false);
  const openDetails = useCallback(() => setDetailsOpen(true), []);
  const closeDetails = useCallback(() => setDetailsOpen(false), []);
  const [shuffle, storeShuffle] = usePersistentState<ShuffleMode>("flacflow.player.shuffle", "off");
  const [repeatMode, setRepeatMode] = usePersistentState<RepeatMode>("flacflow.player.repeat", "off");
  const [replayGain, setReplayGain] = usePersistentState<ReplayGainMode>("flacflow.player.replaygain", "off");
  const prefs = useRef({ shuffle, repeatMode, replayGain, gapless });
  prefs.current = { shuffle, repeatMode, replayGain, gapless };
  const position = useRef(0);
  const startAt = useRef<number | null>(null);
  const wantPlay = useRef(false);
  const comparison = useRef<(() => void) | null>(null);
  const heard = useRef<number | null>(null);
  const errorTimer = useRef<number | undefined>(undefined);
  const wsId = useRef<number | undefined>(undefined);
  const qc = useQueryClient();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const tRef = useRef(t);
  tRef.current = t;

  const idx = queue.entries.findIndex((entry) => entry.key === queue.active);
  const current = queue.entries[idx]?.item ?? null;
  const libraryId = current?.libraryId;
  const { id: listener } = useListeners();
  const [trackListener, setTrackListener] = useState<number>();
  const listenerRef = useRef(listener);
  listenerRef.current = listener;
  useQuery({
    queryKey: [...listeningOptionsKey, listener], queryFn: () => api.libraryListeningOptions(listener), enabled: !!libraryId && !!listener,
    staleTime: 5000, refetchInterval: playing ? 15_000 : false, retry: false,
  });
  const listening = useMemo(() => createListeningRecorder(
    (id) => qc.getQueryData<ListeningOptions>([...listeningOptionsKey, id]),
    () => { void qc.invalidateQueries({ queryKey: listeningDataKey }); },
    () => listenerRef.current ?? 0, setTrackListener,
  ), [qc]);
  const loopQueue = !!libraryId && repeatMode === "all";
  const following = queue.entries[idx + 1] ?? (loopQueue ? queue.entries[0] : undefined);
  const previous = queue.entries[idx - 1] ?? (loopQueue ? queue.entries.at(-1) : undefined);
  const gain = useQuery({ ...replayGainQuery(libraryId ?? 0), enabled: !!libraryId && replayGain !== "off" });
  const gainTags = libraryId ? gain.data : current?.gainTags;
  const appliedReplayGain = useMemo(() => resolveReplayGain(gainTags, replayGain), [gainTags, replayGain]);
  const replayGainPeak = replayGainTrackPeak(gainTags);
  useEffect(() => {
    if (buffered.current) buffered.current.setGain(appliedReplayGain.level);
    else setPlaybackGain(appliedReplayGain.level);
  }, [setPlaybackGain, appliedReplayGain]);

  const setQueue = useCallback((next: PlayQueue) => {
    const stream = buffered.current;
    if (stream) {
      const current = queueRef.current;
      const after = (q: PlayQueue) => q.entries[q.entries.findIndex(row => row.key === q.active) + 1]?.key;
      if (current.active !== next.active || after(current) !== after(next)) stream.cancelNext();
    }
    queueRef.current = next;
    updateQueue(next);
  }, []);

  const saveLibrary = useCallback((next: PlayQueue, time: number) => {
    const active = next.entries.find((entry) => entry.key === next.active);
    if (!active?.item.libraryId) return;
    library.current = { version: 1, queue: next, time };
    setHasLibraryQueue(true);
    if (shouldRemember.current) storeLibraryPlayback(next, time);
  }, []);

  const setRememberQueue = useCallback((enabled: boolean) => {
    shouldRemember.current = enabled;
    remember(enabled);
    const saved = library.current;
    if (enabled && saved) storeLibraryPlayback(saved.queue, saved.time);
    else storeLibraryPlayback(EMPTY_QUEUE, 0);
  }, [remember]);

  const persistPosition = useCallback(() => {
    const q = queueRef.current;
    saveLibrary(q, position.current);
  }, [saveLibrary]);

  const interruptComparison = useCallback(() => {
    const interrupt = comparison.current;
    comparison.current = null;
    interrupt?.();
  }, []);

  const pause = useCallback(() => {
    interruptComparison();
    wantPlay.current = false;
    window.clearTimeout(errorTimer.current);
    transport.current?.pause();
    persistPosition();
  }, [interruptComparison, persistPosition, transport]);

  const resume = useCallback(() => {
    interruptComparison();
    if (buffered.current) {
      wantPlay.current = true;
      void buffered.current.play();
      return;
    }
    const a = audio.current;
    if (!a?.getAttribute("src")) return;
    window.clearTimeout(errorTimer.current);
    wantPlay.current = true;
    if (a.error) {
      startAt.current = position.current;
      a.load();
    }
    resumeAudio();
    void a.play().catch(() => undefined); // Replacing a source can abort an in-flight play call.
  }, [interruptComparison, resumeAudio]);

  const holdForComparison = useCallback((interrupt: () => void) => {
    const resumeAfter = wantPlay.current;
    const entry = queueRef.current.active;
    pause();
    comparison.current = interrupt;
    return () => {
      if (comparison.current !== interrupt) return;
      comparison.current = null;
      if (resumeAfter && queueRef.current.active === entry) resume();
    };
  }, [pause, resume]);

  const seek = useCallback((sec: number) => {
    const a = transport.current;
    if (!a || (!(a instanceof Gapless) && !a.getAttribute("src")) || !Number.isFinite(sec)) return;
    const at = Math.max(0, Number.isFinite(a.duration) ? Math.min(sec, a.duration) : sec);
    listening.suspend();
    beforeSeek(at);
    if (!(a instanceof Gapless) && a.readyState < 1) startAt.current = at;
    else a.currentTime = at;
    position.current = at;
    setClock((c) => ({ ...c, time: at }));
    persistPosition();
  }, [beforeSeek, listening, persistPosition, transport]);

  const discardBuffer = useCallback(() => {
    const old = buffered.current;
    buffered.current = null;
    old?.dispose();
  }, []);
  useEffect(() => discardBuffer, [discardBuffer]);

  const load = useCallback(function load(entry: QueueEntry, at = 0, autoplay = true, native = false) {
    interruptComparison();
    let a = audio.current;
    if (!a) return;
    window.clearTimeout(errorTimer.current);
    const { item } = entry;
    listening.finish();
    const q = { ...queueRef.current, active: entry.key };
    const src = playItemAudioUrl(item);
    discardBuffer();
    const preloaded = standby.current;
    const time = Math.max(0, item.duration ? Math.min(at, item.duration) : at);
    clearRepeat();
    wantPlay.current = false;
    setPlaying(false);
    const index = q.entries.findIndex(row => row.key === entry.key);
    const next = q.entries[index + 1];
    if (!native && prefs.current.gapless && !audioUnavailable && next && eligible(entry, 48000) && eligible(next, 48000)) {
      clearMedia(a);
      clearMedia(preloaded);
      const stream = new Gapless(entry, time, bufferOutput);
      buffered.current = stream;
      startAt.current = null;
      position.current = time;
      setQueue(q);
      setListenMode("normal");
      setClock({ time, duration: item.duration });
      saveLibrary(q, time);
      setPlaybackGain(1, false);
      const tags = qc.getQueryData<Tags>(replayGainKey(item.libraryId!));
      stream.setGain(resolveReplayGain(tags, prefs.current.replayGain).level);
      const update = () => {
        position.current = stream.currentTime;
        setClock({ time: position.current, duration: stream.duration });
        listening.sample(stream, stream.entry.item);
        if (Math.abs((library.current?.time ?? 0) - position.current) >= 2) persistPosition();
      };
      stream.addEventListener("timeupdate", update);
      stream.addEventListener("seeking", listening.suspend);
      stream.addEventListener("playing", () => {
        setPlaying(true);
        if (heard.current !== stream.entry.key && !privateListening() && recordLibraryListening(stream.entry.item)) heard.current = stream.entry.key;
        update();
      });
      stream.addEventListener("pause", () => {
        if (buffered.current !== stream) return;
        update();
        listening.suspend();
        setPlaying(false);
      });
      stream.addEventListener("error", () => {
        if (buffered.current === stream) load(stream.entry, stream.currentTime, wantPlay.current, true);
      });
      stream.addEventListener("ended", () => {
        if (buffered.current !== stream) return;
        listening.sample(stream, stream.entry.item, true);
        if (restartAtEnd()) { resume(); return; }
        listening.finish();
        const live = queueRef.current;
        const i = live.entries.findIndex(row => row.key === live.active);
        const mode = prefs.current.repeatMode;
        const target = mode === "one" ? live.entries[i] : live.entries[i + 1] ?? (mode === "all" ? live.entries[0] : undefined);
        if (target && stream.advance(target)) {
          const advanced = { ...live, active: target.key };
          setQueue(advanced);
          clearRepeat();
          setListenMode("normal");
          saveLibrary(advanced, stream.currentTime);
        } else if (target) load(target);
        else { wantPlay.current = false; setPlaying(false); seek(0); }
      });
      if (autoplay) resume();
      return;
    }
    if (preloaded?.getAttribute("src") === src && !preloaded.error) {
      audio.current = preloaded;
      standby.current = a;
      clearMedia(a);
      a = preloaded;
    } else {
      clearMedia(preloaded);
      a.pause();
    }
    const reused = a === preloaded;
    const ready = reused && a.readyState >= 1;
    startAt.current = ready || time === 0 ? null : time;
    position.current = time;
    setQueue(q);
    setListenMode("normal");
    const duration = ready && Number.isFinite(a.duration) ? a.duration : item.duration;
    setClock({ time, duration });
    saveLibrary(q, time);
    const tags = item.libraryId ? qc.getQueryData<Tags>(replayGainKey(item.libraryId)) : item.gainTags;
    setPlaybackGain(resolveReplayGain(tags, prefs.current.replayGain).level, false);
    a.preload = autoplay ? "auto" : "metadata";
    if (!reused) a.src = src;
    if (ready) a.currentTime = Math.min(time, duration || time);
    if (autoplay) resume();
  }, [audioUnavailable, bufferOutput, clearRepeat, discardBuffer, interruptComparison, listening,
    persistPosition, qc, restartAtEnd, resume, saveLibrary, seek, setListenMode, setPlaybackGain, setQueue]);

  const close = useCallback(() => {
    interruptComparison();
    listening.finish();
    const q = queueRef.current;
    if (q.entries.some((entry) => entry.item.libraryId)) {
      library.current = null;
      setHasLibraryQueue(false);
      storeLibraryPlayback(EMPTY_QUEUE, 0);
    }
    wantPlay.current = false;
    window.clearTimeout(errorTimer.current);
    discardBuffer();
    clearMedia(audio.current);
    clearMedia(standby.current);
    clearRepeat();
    setListenMode("normal");
    setQueue(EMPTY_QUEUE);
    setPlaying(false);
    startAt.current = null;
    position.current = 0;
    setClock({ time: 0, duration: 0 });
  }, [clearRepeat, discardBuffer, interruptComparison, listening, setListenMode, setQueue]);

  const toggle = useCallback(() => {
    if (transport.current?.paused) resume();
    else pause();
  }, [pause, resume, transport]);

  const replace = useCallback((items: PlayItem[], index: number, at?: number) => {
    const entries = queueEntries(items);
    const entry = entries[index];
    if (!entry) return;
    const old = queueRef.current;
    if (old.entries[0]?.item.libraryId && !entry.item.libraryId) persistPosition();
    wsId.current = ws.data?.id;
    const q = { entries, active: entry.key };
    setQueue(entry.item.libraryId ? orderQueue(q, prefs.current.shuffle) : q);
    load(entry, at);
  }, [load, persistPosition, setQueue, ws.data?.id]);

  const play = useCallback((item: PlayItem, items?: PlayItem[], at?: number) => {
    if ((buffered.current?.entry.item.audioUrl ?? audio.current?.getAttribute("src")) === playItemAudioUrl(item)) {
      if (at === undefined) toggle();
      else if (items) {
        const index = items.findIndex((other) => playItemAudioUrl(other) === playItemAudioUrl(item));
        if (index >= 0) replace(items, index, at);
        else { seek(at); resume(); }
      } else { seek(at); resume(); }
      return;
    }
    const index = items?.findIndex((other) => playItemAudioUrl(other) === playItemAudioUrl(item)) ?? -1;
    if (items && index >= 0) replace(items, index, at);
    else replace([item], 0, at);
  }, [replace, resume, seek, toggle]);

  const playNow = useCallback((items: PlayItem[]) => replace(items, 0), [replace]);

  const addEntries = useCallback((items: PlayItem[], next: boolean) => {
    if (!items.length || items.some((item) => !item.libraryId)) return;
    const active = queueRef.current;
    const entries = queueEntries(items);
    if (active.entries.length > 0 && !active.entries[0]?.item.libraryId) {
      const saved = library.current;
      saveLibrary(insertQueue(saved?.queue ?? EMPTY_QUEUE, entries, next), saved?.time ?? 0);
      return;
    }
    const inserted = insertQueue(active, entries, next);
    setQueue(inserted);
    if (active.entries.length === 0) load(entries[0]!, 0, false);
    else persistPosition();
  }, [load, persistPosition, saveLibrary, setQueue]);
  const playNext = useCallback((items: PlayItem[]) => addEntries(items, true), [addEntries]);
  const append = useCallback((items: PlayItem[]) => addEntries(items, false), [addEntries]);

  const restoreLibraryQueue = useCallback(() => {
    const saved = library.current;
    if (!saved) return;
    const entry = saved.queue.entries.find((item) => item.key === saved.queue.active);
    if (!entry || queueRef.current.active === entry.key) return;
    setQueue(saved.queue);
    load(entry, saved.time, false);
  }, [load, setQueue]);

  const playEntry = useCallback((key: number) => {
    const q = queueRef.current;
    if (q.active === key) { toggle(); return; }
    const entry = q.entries.find((item) => item.key === key);
    if (entry) load(entry);
  }, [load, toggle]);

  const moveEntry = useCallback((key: number, offset: number) => {
    setQueue(moveQueueEntry(queueRef.current, key, offset));
    persistPosition();
  }, [persistPosition, setQueue]);

  const removeEntry = useCallback((key: number) => {
    const q = queueRef.current;
    const index = q.entries.findIndex((entry) => entry.key === key);
    if (index < 0) return;
    if (q.entries.length === 1) { close(); return; }
    const entries = q.entries.filter((entry) => entry.key !== key);
    const original = q.original?.filter((entry) => entry !== key);
    const playingBefore = wantPlay.current;
    if (q.active === key) {
      const entry = entries[index] ?? entries[index - 1]!;
      setQueue({ entries, original, active: entry.key });
      load(entry, 0, playingBefore && index < entries.length);
    } else {
      setQueue({ ...q, entries, original });
      persistPosition();
    }
  }, [close, load, persistPosition, setQueue]);

  const setShuffle = useCallback((mode: ShuffleMode) => {
    storeShuffle(mode);
    const q = queueRef.current;
    if (!q.entries[0]?.item.libraryId) return;
    setQueue(orderQueue(q, mode));
    persistPosition();
  }, [persistPosition, setQueue, storeShuffle]);

  const next = useCallback(() => { if (following) load(following); }, [following, load]);
  const prev = useCallback(() => {
    if (position.current > 3 || !previous) seek(0);
    else load(previous);
  }, [previous, seek, load]);

  // Register before restoring, including on the standby element. Ignore events from inactive sources.
  useEffect(() => {
    const cleanups = elements.current.map((a) => {
      let audible = false;
      const stillActive = (key: number) => !buffered.current && a === audio.current && queueRef.current.active === key;
      const item = () => {
        const q = queueRef.current;
        return q.entries.find((entry) => entry.key === q.active)?.item;
      };
      const interrupt = () => {
        audible = false;
        if (!buffered.current && audio.current === a) listening.suspend();
      };
      const restart = () => {
        if (buffered.current || audio.current !== a || a.paused || a.seeking || a.readyState < 3) return;
        audible = true;
        listening.sample(a, item());
      };
      const on = {
        play: () => {
          if (buffered.current || a !== audio.current || a.paused) return;
          heard.current = null;
          setPlaying(true);
        },
        playing: () => {
          if (buffered.current || a !== audio.current || a.paused) return;
          restart();
          if (heard.current !== queueRef.current.active && !privateListening() && recordLibraryListening(item())) heard.current = queueRef.current.active;
        },
        waiting: interrupt,
        seeking: interrupt,
        seeked: restart,
        ratechange: () => { interrupt(); restart(); },
        pause: () => {
          if (buffered.current || audio.current !== a || !a.paused) return;
          if (audible) listening.sample(a, item(), true);
          interrupt();
          setPlaying(false);
          persistPosition();
        },
        timeupdate: () => {
          if (buffered.current || a !== audio.current || startAt.current !== null || !a.getAttribute("src")) return;
          if (audible && !a.paused) listening.sample(a, item());
          position.current = a.currentTime;
          setClock((c) => ({ ...c, time: a.currentTime }));
          if (Math.abs((library.current?.time ?? 0) - a.currentTime) >= 2) persistPosition();
        },
        loadedmetadata: () => {
          if (buffered.current || a !== audio.current) return;
          if (startAt.current !== null) {
            a.currentTime = Number.isFinite(a.duration) ? Math.min(startAt.current, a.duration) : startAt.current;
            startAt.current = null;
            position.current = a.currentTime;
          }
          setClock((c) => ({ time: a.currentTime, duration: Number.isFinite(a.duration) && a.duration > 0 ? a.duration : c.duration }));
        },
        ended: () => {
          // WebKit can emit ended when a paused seek reaches the last sample.
          if (buffered.current || a !== audio.current || !wantPlay.current) return;
          if (audible) listening.sample(a, item(), true);
          if (restartAtEnd()) { resume(); return; }
          listening.finish();
          const q = queueRef.current;
          const i = q.entries.findIndex((entry) => entry.key === q.active);
          const entry = q.entries[i];
          if (entry?.item.libraryId && prefs.current.repeatMode === "one") { seek(0); resume(); return; }
          const nextItem = q.entries[i + 1] ?? (entry?.item.libraryId && prefs.current.repeatMode === "all" ? q.entries[0] : undefined);
          if (nextItem) load(nextItem);
          else { wantPlay.current = false; seek(0); }
        },
        error: () => {
          interrupt();
          if (buffered.current || a !== audio.current || !a.getAttribute("src") || !wantPlay.current) return;
          const q = queueRef.current;
          const index = q.entries.findIndex((entry) => entry.key === q.active);
          const item = q.entries[index]?.item;
          if (!item) return;
          const tr = tRef.current;
          const why = item.corrupt ? tr("player.errorCorrupt") :
            a.error?.code === 2 ? tr("player.errorNetwork") : a.error?.code === 3 ? tr("player.errorDecode") :
              a.error?.code === 4 ? tr("player.errorFormat") : tr("player.errorUnknown");
          const reportError = () => {
            if (!stillActive(q.active) || !wantPlay.current) return;
            const following = queueRef.current.entries[queueRef.current.entries.findIndex((entry) => entry.key === q.active) + 1];
            toast(`${tr("player.error", { name: item.title })}: ${why}.${following ? ` ${tr("player.skipping")}` : ""}`, "error");
            setPlaying(false);
            if (!following) {
              if (!item.libraryId) close();
              else wantPlay.current = false;
              return;
            }
            // Recheck the live queue in case the listener reorders or removes entries after this error.
            errorTimer.current = window.setTimeout(() => {
              if (!stillActive(q.active) || !wantPlay.current) return;
              const entries = queueRef.current.entries;
              const nextItem = entries[entries.findIndex((entry) => entry.key === q.active) + 1];
              if (nextItem) load(nextItem);
              else wantPlay.current = false;
            }, 1500);
          };
          if (item.audioUrl) { reportError(); return; }
          void qc.fetchQuery({ queryKey: ["workspace"], queryFn: api.workspace, staleTime: 0 }).then((w) => {
            if (!stillActive(q.active)) return;
            if (w.status !== "loaded" || w.id !== wsId.current) close();
            else reportError();
          }).catch(() => { if (stillActive(q.active)) close(); });
        },
      };
      for (const [event, handler] of Object.entries(on)) a.addEventListener(event, handler);
      return () => { for (const [event, handler] of Object.entries(on)) a.removeEventListener(event, handler); };
    });
    const pagehide = () => {
      listening.suspend();
      persistPosition();
    };
    window.addEventListener("pagehide", pagehide);
    return () => {
      for (const cleanup of cleanups) cleanup();
      window.removeEventListener("pagehide", pagehide);
    };
  }, [close, listening, persistPosition, qc, restartAtEnd, resume, seek, load]);
  useEffect(() => {
    if (restored.current) return;
    restored.current = true;
    restoreLibraryQueue();
  }, [restoreLibraryQueue]);

  // Let the browser buffer on the very element that will play next, bounded to one successor.
  const preload = !!libraryId && playing && !repeat.range.active && repeatMode !== "one"
    && clock.duration > 0 && clock.duration - clock.time <= 15 && following?.key !== queue.active;
  const preloadItem = preload ? following?.item : undefined;
  useEffect(() => {
    const stream = buffered.current;
    if (stream && gapless && following && preloadItem && eligible(following, sampleRate ?? 48000)) {
      const gain = replayGain === "off" ? Promise.resolve(1) : qc.fetchQuery(replayGainQuery(preloadItem.libraryId!))
        .then(tags => resolveReplayGain(tags, replayGain).level).catch(() => 1);
      void stream.prepare(following, gain);
      return () => stream.cancelNext();
    }
    const a = standby.current;
    if (!a) return;
    if (!preloadItem) { clearMedia(a); return; }
    const url = playItemAudioUrl(preloadItem);
    if (a.getAttribute("src") !== url) {
      a.preload = "auto";
      a.src = url;
    }
    if (preloadItem.libraryId && replayGain !== "off") void qc.prefetchQuery(replayGainQuery(preloadItem.libraryId));
  }, [following, preloadItem, gapless, sampleRate, replayGain, qc, queue.active]);

  const previewUrl = current?.previewKey ? current.audioUrl : undefined;
  useEffect(() => () => {
    if (previewUrl?.startsWith("blob:")) URL.revokeObjectURL(previewUrl);
  }, [previewUrl]);

  useEffect(() => {
    if (!current || (current.audioUrl && !current.previewKey) || !ws.data) return;
    if (ws.data.status !== "loaded" || (wsId.current !== undefined && ws.data.id !== wsId.current)) close();
  }, [current, ws.data, close]);

  const hasTrack = current !== null;
  useEffect(() => {
    document.documentElement.style.setProperty("--player-h", hasTrack ? `${PLAYER_H}px` : "0px");
    return () => document.documentElement.style.setProperty("--player-h", "0px");
  }, [hasTrack]);

  useEffect(() => {
    if (!hasTrack) return;
    const onKey = (e: KeyboardEvent) => {
      if (comparison.current) return;
      if (e.code !== "Space" || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
      const el = e.target as HTMLElement | null;
      if (isTextEntry(el) || el?.closest("button, a, input, select, summary, [role=button], [role=menuitem], [role=option]")) return;
      e.preventDefault();
      toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [hasTrack, toggle]);

  const now = useCallback(() => startAt.current ?? transport.current?.currentTime ?? 0, [transport]);
  const playbackRate = audio.current?.playbackRate ?? 1;
  const hasPrev = !!previous;
  const hasNext = !!following;
  useMediaSession({ current, playing, playbackRate, ...clock, resume, pause, seek, now, prev, next, hasPrev, hasNext });
  const state = useMemo<PlayerState>(
    () => ({ prepareAudio: resumeAudio, holdForComparison, repeat, current, playing, hasPrev, hasNext, play, toggle, seek, next, prev, close, now,
      eqSettings, setEqSettings, listenMode, setListenMode, sampleRate, playbackRate, monitorOutput, monitorEq, appliedReplayGain, replayGainPeak,
      audioReady, audioUnavailable, volume, setVolume, queue, playNow, playNext, append, playEntry, moveEntry, removeEntry,
      shuffle, setShuffle, repeatMode, setRepeatMode, rememberQueue, setRememberQueue, gapless, setGapless, replayGain, setReplayGain, hasLibraryQueue, restoreLibraryQueue,
      trackListener, detailsOpen, openDetails, closeDetails }),
    [resumeAudio, holdForComparison, repeat, current, playing, hasPrev, hasNext, play, toggle, seek, next, prev, close, now,
      eqSettings, setEqSettings, listenMode, setListenMode, sampleRate, playbackRate, monitorOutput, monitorEq, appliedReplayGain, replayGainPeak,
      audioReady, audioUnavailable, volume, setVolume, queue, playNow, playNext, append, playEntry, moveEntry, removeEntry,
      shuffle, setShuffle, repeatMode, setRepeatMode, rememberQueue, setRememberQueue, gapless, setGapless, replayGain, setReplayGain, hasLibraryQueue, restoreLibraryQueue,
      trackListener, detailsOpen, openDetails, closeDetails],
  );
  return (
    <StateCtx.Provider value={state}>
      <ClockCtx.Provider value={clock}>{children}</ClockCtx.Provider>
    </StateCtx.Provider>
  );
}

/** Play / pause icon button of a track (table row, selection panel). */
export function TrackPlayButton({ trackId, audioUrl, onPlay, className = "" }: {
  trackId: number; audioUrl?: string; onPlay: (id: number) => void; className?: string;
}) {
  const t = useT();
  const p = usePlayer();
  const active = audioIdentity(p.current) === (audioUrl ?? api.trackAudioUrl(trackId)) && p.playing;
  const label = active ? t("player.pause") : t("player.playTrack");
  return (
    <button
      type="button"
      className={`shrink-0 rounded-chip p-0.5 text-zinc-500 hover:bg-zinc-200 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-700 dark:hover:text-zinc-100 ${className}`}
      title={label}
      aria-label={label}
      data-testid="track-play"
      onClick={(e) => {
        e.stopPropagation();
        onPlay(trackId);
      }}
      onDoubleClick={(e) => e.stopPropagation()}
    >
      {active ? <Pause size={14} /> : <Play size={14} />}
    </button>
  );
}

/** The slim bar fixed at the bottom of the page. */
export function PlayerBar() {
  const t = useT();
  const p = usePlayer();
  const { time, duration } = usePlayerClock();
  const [analysis, setAnalysis] = useState<AnalysisTab | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const moreButton = useRef<HTMLButtonElement>(null);
  const controls = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!moreOpen) return;
    const dismiss = (event: Event) => {
      if (event.target instanceof Node && !controls.current?.contains(event.target) && !moreButton.current?.contains(event.target))
        setMoreOpen(false);
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [moreOpen]);
  const hasTrack = p.current !== null;
  const ambientSeed = p.current ? (p.current.albumId ?? p.current.id) : null;
  useEffect(() => {
    setAmbientSeed(ambientSeed);
    return () => setAmbientSeed(null);
  }, [ambientSeed]);
  useEffect(() => {
    if (!hasTrack) { setMoreOpen(false); setRepeatOpen(false); setLyricsOpen(false); setAnalysis(null); }
  }, [hasTrack]);

  const [lyricsOpen, setLyricsOpen] = useState(false);
  const [repeatOpen, setRepeatOpen] = useState(false);
  useEffect(() => {
    if (p.detailsOpen) { setRepeatOpen(false); setLyricsOpen(false); }
  }, [p.detailsOpen]);
  const repeatButton = useRef<HTMLButtonElement>(null);
  const closeRepeat = () => {
    setRepeatOpen(false);
    (repeatButton.current?.offsetWidth ? repeatButton : moreButton).current?.focus();
  };
  const lyricsButton = useRef<HTMLButtonElement>(null);
  const closeLyrics = () => {
    setLyricsOpen(false);
    (lyricsButton.current?.offsetWidth ? lyricsButton : moreButton).current?.focus();
  };
  const details = p.detailsOpen && <PlayerDetails openEq={() => setAnalysis("eq")} openCompare={() => setAnalysis("compare")} openSpectrum={() => setAnalysis("spectrum")} />;
  if (!p.current) return details || null;
  // Dialogs should restore focus to the visible trigger after the mobile controls close.
  const prepareDialog = (trigger: HTMLButtonElement) => {
    (moreButton.current?.offsetWidth ? moreButton.current : trigger).focus({ preventScroll: true });
    setMoreOpen(false);
  };
  const btn = "btn btn-ghost btn-icon";
  const repeatActive = p.repeat.range.active;
  const repeatLabel = t(repeatActive ? "player.repeatStop" : "player.repeatTitle");
  return (
    <div
      role="region"
      aria-label={t("player.bar")}
      data-testid="player-bar"
      data-now-playing={JSON.stringify({
        title: p.current.title, artist: p.current.artist, album: p.current.album,
        albumId: p.current.albumId, library: !!p.current.libraryId, cover: !!p.current.coverUrl,
        format: p.current.format, playing: p.playing, time: Math.floor(time), duration,
        previous: p.hasPrev || time > 3, next: p.hasNext,
      })}
      className="ff-player-bar fixed inset-x-0 bottom-0 z-30 border-t border-zinc-200 bg-white/95 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/95"
      style={{ height: PLAYER_H }}
    >
      <div className="ff-player-inner mx-auto flex h-full max-w-[1600px] items-center gap-1 px-2 sm:gap-2 sm:px-4">
        <button type="button" className={btn} onClick={p.prev} disabled={!p.hasPrev && time <= 3} aria-label={t("player.previous")} title={t("player.previous")} data-testid="player-prev">
          <SkipBack size={16} />
        </button>
        <button type="button" className="btn btn-primary btn-icon ff-play" onClick={p.toggle} aria-label={p.playing ? t("player.pause") : t("player.play")} title={p.playing ? t("player.pause") : t("player.play")} data-testid="player-toggle">
          {p.playing ? <Pause size={16} /> : <Play size={16} />}
        </button>
        <button type="button" className={btn} onClick={p.next} disabled={!p.hasNext} aria-label={t("player.next")} title={t("player.next")} data-testid="player-next">
          <SkipForward size={16} />
        </button>
        <button type="button" onClick={p.openDetails} title={t("player.nowPlaying")} aria-haspopup="dialog"
          className="flex min-w-0 flex-1 sm:flex-initial items-center gap-1.5 rounded-chip px-1 text-start leading-tight hover:bg-zinc-500/10 sm:mx-2 sm:w-56" data-testid="player-title">
          <span className="sr-only">{t("player.nowPlaying")}</span>
          <ListOrdered size={16} className="hidden shrink-0 text-zinc-500 sm:block dark:text-zinc-400" aria-hidden />
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium">{p.current.title}</span>
            <span className="block truncate text-xs text-zinc-500 dark:text-zinc-400">{p.current.album}</span>
          </span>
        </button>
        <button type="button" className={`${btn} sm:hidden`} ref={moreButton} aria-label={t("player.controls")}
          aria-expanded={moreOpen} aria-controls="player-controls" data-testid="player-more"
          onKeyDown={(e) => { if (e.key === "Escape") setMoreOpen(false); }}
          onClick={(e) => { e.currentTarget.focus(); setMoreOpen(!moreOpen); }}>
          <Ellipsis size={16} aria-hidden />
        </button>
        <div id="player-controls" ref={controls} className={`ff-player-controls sm:contents ${moreOpen ? "flex" : "hidden"}`}
          onKeyDown={(e) => {
            if (e.key === "Escape" && moreOpen) {
              setMoreOpen(false);
              moreButton.current?.focus();
            }
          }}>
          <span className="w-10 shrink-0 text-right text-xs tabular-nums text-zinc-500 dark:text-zinc-400" data-testid="player-time">
            {formatDuration(time)}
          </span>
          <PlayerSeek time={time} duration={duration} onSeek={p.seek} className="min-w-10" testId="player-seek" />
          <span className="hidden w-10 shrink-0 text-xs tabular-nums text-zinc-500 sm:block dark:text-zinc-400">{formatDuration(duration)}</span>
          <button type="button"
            className={btn + " relative"} data-active={p.eqSettings.enabled && p.audioReady}
            onClick={(e) => { prepareDialog(e.currentTarget); setAnalysis("eq"); }} aria-label={t(p.eqSettings.enabled && p.audioReady ? "player.eqActive" : "player.eqTitle")} title={t(p.eqSettings.enabled && p.audioReady ? "player.eqActive" : "player.eqTitle")}
            aria-haspopup="dialog" data-testid="player-eq-open">
            <SlidersHorizontal size={16} />
            {p.eqSettings.enabled && p.audioReady && <span aria-hidden className="absolute right-0.5 top-0.5 size-1.5 rounded-full bg-current" />}
          </button>
          <button type="button" className={btn} onClick={(e) => { prepareDialog(e.currentTarget); setRepeatOpen(false); setAnalysis("spectrum"); }}
            aria-label={t(p.eqSettings.enabled ? "spectrum.compare" : "workspace.spectrogram")} title={t(p.eqSettings.enabled ? "spectrum.compare" : "workspace.spectrogram")} aria-haspopup="dialog" data-testid="player-spectrum-open">
            <ChartNoAxesCombined size={16} />
          </button>
          <button type="button" ref={repeatButton}
            className={btn}
            onClick={() => {
              if (repeatActive) p.repeat.stop();
              else {
                setLyricsOpen(false);
                setRepeatOpen(!repeatOpen);
              }
            }}
            aria-label={repeatLabel} title={repeatLabel} aria-expanded={repeatOpen}
            aria-controls={repeatOpen ? "player-repeat" : undefined} data-active={repeatActive} data-testid="player-repeat-open">
            <Repeat2 size={16} />
          </button>
          <button type="button" className={btn} ref={lyricsButton}
            onClick={() => { setRepeatOpen(false); setLyricsOpen(!lyricsOpen); }} aria-label={t("player.lyricsTitle")} title={t("player.lyricsTitle")}
            aria-expanded={lyricsOpen} aria-controls={lyricsOpen ? "player-lyrics" : undefined} data-testid="player-lyrics-open">
            <ListMusic size={16} />
          </button>
        </div>
        <button type="button" className={btn} onClick={() => { setLyricsOpen(false); setAnalysis(null); setRepeatOpen(false); p.close(); }} aria-label={t("player.close")} title={t("player.close")} data-testid="player-close">
          <X size={16} />
        </button>
      </div>
      {repeatOpen && (
        <PlayerRepeat key={p.current.id} start={p.repeat.range.start} end={p.repeat.range.end}
          onMarkStart={p.repeat.markStart} onMarkEnd={p.repeat.markEnd} onStart={() => { p.repeat.start(); closeRepeat(); }}
          onClear={p.repeat.clear} onClose={closeRepeat} />
      )}
      {lyricsOpen && <PlayerLyrics item={p.current} time={time} duration={duration} onSeek={p.seek} onClose={closeLyrics} />}
      {details}
      {analysis && <PlayerAnalysis item={p.current} tab={analysis} onTab={setAnalysis} onClose={() => setAnalysis(null)} />}
    </div>
  );
}

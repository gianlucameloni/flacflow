import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChartNoAxesCombined, ListMusic, Pause, Play, Repeat2, SkipBack, SkipForward, SlidersHorizontal, X } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { TrackRow } from "../api/types";
import type { EqSettings, ListenMode } from "../audio/equalizer";
import { useAbRepeat } from "../audio/useAbRepeat";
import { usePlayerEqualizer } from "../audio/usePlayerEqualizer";
import { isTextEntry, lookup } from "../grid/tags";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { PlayerEqualizer } from "./PlayerEqualizer";
import { PlayerSpectrumDialog } from "./PlayerSpectrumDialog";

import { PlayerLyrics } from "./PlayerLyrics";
import { PlayerRepeat } from "./PlayerRepeat";
import { toast } from "./Toast";

/** Height of the player bar (px): the page keeps this much free at the bottom while it is visible. */
export const PLAYER_H = 48;

export interface PlayItem {
  id: number;
  title: string;
  album: string;
  duration: number;
  channels?: number;
  sampleRate?: number;
  size?: number;
  /** Explicit same-origin source for a track outside the workspace. */
  audioUrl?: string;
  /** Workspace source for an item that plays a different file, such as a staged export preview. */
  sourceTrackId?: number;
  previewKey?: string;
  /** the integrity check found the file corrupt: a failure to play is explained with it */
  corrupt?: boolean;
}

export const playItemAudioUrl = (item: PlayItem) => item.audioUrl ?? api.trackAudioUrl(item.id);
const audioIdentity = (item: PlayItem | null | undefined) => item ? playItemAudioUrl(item) : null;

export const toPlayItem = (t: TrackRow, albumName?: string): PlayItem => ({
  id: t.id,
  title: lookup(t.tags, "TITLE")?.[0] || t.filename,
  album: t.album_name ?? albumName ?? "",
  duration: t.duration,
  channels: t.channels,
  sampleRate: t.sample_rate,
  size: t.size,
  corrupt: t.integrity?.status === "corrupt",
});

/** The tracks of the album of `track`, in the order of `all`. */
export const albumQueue = (all: readonly TrackRow[], track: TrackRow, albumName?: string): PlayItem[] =>
  all.filter((t) => t.album_id === track.album_id).map((t) => toPlayItem(t, albumName));

interface PlayerState {
  prepareAudio: () => void;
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
  playbackRate: number;
  volume: number;
  setVolume: (volume: number) => void;
  /** start (or resume, when it is already the current one) a track; `at` seconds when given */
  play: (item: PlayItem, queue?: PlayItem[], at?: number) => void;
  toggle: () => void;
  seek: (sec: number) => void;
  next: () => void;
  prev: () => void;
  close: () => void;
  /** live clock, for per-frame readers (the spectrogram cursor): seconds */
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

/**
 * The single global player (DESIGN 17.3): one <audio> element living above the router outlet, so playback survives
 * navigation. Workspace tracks stop when the workspace closes or changes.
 */
export function PlayerProvider({ children }: { children: ReactNode }) {
  const t = useT();
  const audio = useRef<HTMLAudioElement | null>(null);
  if (audio.current === null && typeof Audio !== "undefined") audio.current = new Audio();
  const {
    eqSettings, setEqSettings, listenMode, setListenMode, volume, setVolume, sampleRate,
    audioReady, audioUnavailable, resumeAudio,
  } = usePlayerEqualizer(audio);
  const { controls: repeat, beforeSeek, restartAtEnd } = useAbRepeat(audio);
  const { clear: clearRepeat } = repeat;
  const [current, setCurrent] = useState<PlayItem | null>(null);
  const [queue, setQueue] = useState<PlayItem[]>([]);
  const [playing, setPlaying] = useState(false);
  const [clock, setClock] = useState<PlayerClock>({ time: 0, duration: 0 });
  const startAt = useRef<number | null>(null);
  const wsId = useRef<number | undefined>(undefined);
  const qc = useQueryClient();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const tRef = useRef(t);
  tRef.current = t;
  const playRef = useRef<{ current: PlayItem | null; next: PlayItem | undefined; load: (i: PlayItem) => void }>({ current: null, next: undefined, load: () => undefined });

  const startPlayback = useCallback((a: HTMLAudioElement) => {
    resumeAudio();
    void a.play().catch(() => undefined); // an abort by a newer load is not an error
  }, [resumeAudio]);

  const load = useCallback((item: PlayItem, at?: number) => {
    const a = audio.current;
    if (!a) return;
    clearRepeat();
    startAt.current = at ?? null;
    a.src = playItemAudioUrl(item);
    setListenMode("normal");
    setCurrent(item);
    setClock({ time: at ?? 0, duration: item.duration });
    startPlayback(a);
  }, [clearRepeat, setListenMode, startPlayback]);

  const close = useCallback(() => {
    clearRepeat();
    const a = audio.current;
    if (a) {
      a.pause();
      a.removeAttribute("src");
      a.load();
    }
    setListenMode("normal");
    setCurrent(null);
    setQueue([]);
    setPlaying(false);
    setClock({ time: 0, duration: 0 });
  }, [clearRepeat, setListenMode]);

  const currentUrl = audioIdentity(current);
  const idx = queue.findIndex((q) => playItemAudioUrl(q) === currentUrl);
  const hasPrev = idx > 0;
  const hasNext = idx >= 0 && idx < queue.length - 1;

  const play = useCallback(
    (item: PlayItem, q?: PlayItem[], at?: number) => {
      const a = audio.current;
      if (!a) return;
      const url = playItemAudioUrl(item);
      if (currentUrl === url && at === undefined) {
        if (a.paused) startPlayback(a);
        else a.pause();
        return;
      }
      if (currentUrl === url && at !== undefined) {
        if (q?.some((x) => playItemAudioUrl(x) === url)) setQueue(q);
        beforeSeek(at);
        a.currentTime = at;
        if (a.paused) startPlayback(a);
        return;
      }
      wsId.current = ws.data?.id;
      setQueue(q && q.some((x) => playItemAudioUrl(x) === url) ? q : [item]);
      load(item, at);
    },
    [beforeSeek, currentUrl, load, startPlayback, ws.data?.id],
  );

  const toggle = useCallback(() => {
    const a = audio.current;
    if (!a || !current) return;
    if (a.paused) startPlayback(a);
    else a.pause();
  }, [current, startPlayback]);

  const seek = useCallback((sec: number) => {
    const a = audio.current;
    if (!a) return;
    const at = Math.max(0, sec);
    beforeSeek(at);
    a.currentTime = at;
    setClock((c) => ({ ...c, time: at })); // the slider follows at once
  }, [beforeSeek]);

  const next = useCallback(() => {
    const n = queue[idx + 1];
    if (n) load(n);
  }, [queue, idx, load]);

  const prev = useCallback(() => {
    const a = audio.current;
    const p = queue[idx - 1];
    if (a && (a.currentTime > 3 || !p)) seek(0);
    else if (p) load(p);
  }, [queue, idx, load, seek]);

  playRef.current = { current, next: queue[idx + 1], load };

  // element events -> state
  useEffect(() => {
    const a = audio.current;
    if (!a) return;
    const on = {
      play: () => setPlaying(true),
      pause: () => setPlaying(false),
      timeupdate: () => setClock((c) => ({ ...c, time: a.currentTime })),
      loadedmetadata: () => {
        if (startAt.current !== null) {
          a.currentTime = startAt.current;
          startAt.current = null;
        }
        setClock((c) => ({ ...c, duration: Number.isFinite(a.duration) && a.duration > 0 ? a.duration : c.duration }));
      },
      error: () => {
        if (!a.getAttribute("src")) return;
        // a closed workspace also ends here: only a track that cannot be read in a live workspace is reported
        const { current: item, next: following, load: loadItem } = playRef.current;
        const tr = tRef.current;
        const code = a.error?.code;
        const why = item?.corrupt
          ? tr("player.errorCorrupt")
          : code === 2
            ? tr("player.errorNetwork")
            : code === 3
              ? tr("player.errorDecode")
              : code === 4
                ? tr("player.errorFormat")
                : tr("player.errorUnknown");
        const reportError = () => {
          if (audioIdentity(playRef.current.current) !== audioIdentity(item)) return;
          toast(`${tr("player.error", { name: item?.title ?? "" })}: ${why}.${following ? ` ${tr("player.skipping")}` : ""}`, "error");
          if (!following) return close();
          // Short pause so the toast can be read, unless another track was chosen meanwhile.
          setTimeout(() => {
            if (audioIdentity(playRef.current.current) === audioIdentity(item)) loadItem(following);
          }, 1500);
        };
        if (item?.audioUrl) {
          reportError();
          return;
        }
        void qc
          .fetchQuery({ queryKey: ["workspace"], queryFn: api.workspace, staleTime: 0 })
          .then((w) => {
            if (audioIdentity(playRef.current.current) !== audioIdentity(item)) return;
            if (w.status !== "loaded" || w.id !== wsId.current) return close();
            reportError();
          })
          .catch(() => {
            if (audioIdentity(playRef.current.current) === audioIdentity(item)) close();
          });
      },
    };
    for (const [k, f] of Object.entries(on)) a.addEventListener(k, f);
    return () => {
      for (const [k, f] of Object.entries(on)) a.removeEventListener(k, f);
    };
  }, [close, qc]);

  // end of a track: the next one of the album, otherwise stop at the start
  useEffect(() => {
    const a = audio.current;
    if (!a) return;
    const onEnded = () => {
      if (restartAtEnd()) {
        startPlayback(a);
        return;
      }
      const n = queue[idx + 1];
      if (n) load(n);
      else {
        a.currentTime = 0;
        setClock((c) => ({ ...c, time: 0 }));
      }
    };
    a.addEventListener("ended", onEnded);
    return () => a.removeEventListener("ended", onEnded);
  }, [queue, idx, load, restartAtEnd, startPlayback]);

  const previewUrl = current?.previewKey ? current.audioUrl : undefined;
  useEffect(() => () => {
    if (previewUrl?.startsWith("blob:")) URL.revokeObjectURL(previewUrl);
  }, [previewUrl]);

  // the workspace closed or changed: stop and clear
  const wsStatus = ws.data?.status;
  const wsNow = ws.data?.id;
  useEffect(() => {
    if (!current || (current.audioUrl && !current.previewKey) || !ws.data) return;
    if (wsStatus !== "loaded" || (wsId.current !== undefined && wsNow !== wsId.current)) close();
  }, [current, ws.data, wsStatus, wsNow, close]);

  // the page keeps the space of the bar free
  useEffect(() => {
    document.documentElement.style.setProperty("--player-h", current ? `${PLAYER_H}px` : "0px");
    return () => document.documentElement.style.setProperty("--player-h", "0px");
  }, [current]);

  // Space toggles playback unless focus is on something that uses it
  useEffect(() => {
    if (!current) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
      const el = e.target as HTMLElement | null;
      if (isTextEntry(el) || el?.closest("button, a, input, summary, [role=button], [role=menuitem], [role=option]")) return;
      e.preventDefault();
      toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [current, toggle]);

  const now = useCallback(() => audio.current?.currentTime ?? 0, []);
  const playbackRate = audio.current?.playbackRate ?? 1;
  const state = useMemo<PlayerState>(
    () => ({
      prepareAudio: resumeAudio, repeat, current, playing, hasPrev, hasNext, play, toggle, seek, next, prev, close, now,
      eqSettings, setEqSettings, listenMode, setListenMode, sampleRate, playbackRate,
      audioReady, audioUnavailable, volume, setVolume,
    }),
    [resumeAudio, repeat, current, playing, hasPrev, hasNext, play, toggle, seek, next, prev, close, now,
      eqSettings, setEqSettings, listenMode, setListenMode, sampleRate, playbackRate,
      audioReady, audioUnavailable, volume, setVolume],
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
      className={`shrink-0 rounded p-0.5 text-zinc-500 hover:bg-zinc-200 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-700 dark:hover:text-zinc-100 ${className}`}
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
  const [eqOpen, setEqOpen] = useState(false);
  const [spectrumOpen, setSpectrumOpen] = useState(false);
  const hasTrack = p.current !== null;
  useEffect(() => {
    if (!hasTrack) { setSpectrumOpen(false); setRepeatOpen(false); setLyricsOpen(false); setEqOpen(false); }
  }, [hasTrack]);

  const [lyricsOpen, setLyricsOpen] = useState(false);
  const [repeatOpen, setRepeatOpen] = useState(false);
  const repeatButton = useRef<HTMLButtonElement>(null);
  const closeRepeat = () => {
    setRepeatOpen(false);
    repeatButton.current?.focus();
  };
  const lyricsButton = useRef<HTMLButtonElement>(null);
  const closeLyrics = () => {
    setLyricsOpen(false);
    lyricsButton.current?.focus();
  };
  if (!p.current) return null;
  const btn = "btn btn-ghost btn-icon";
  const repeatActive = p.repeat.range.active;
  const repeatLabel = t(repeatActive ? "player.repeatStop" : "player.repeatTitle");
  return (
    <div
      role="region"
      aria-label={t("player.bar")}
      data-testid="player-bar"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-zinc-200 bg-white/95 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/95"
      style={{ height: PLAYER_H }}
    >
      <div className="mx-auto flex h-full max-w-[1600px] items-center gap-1 px-2 sm:gap-2 sm:px-4">
        <button type="button" className={btn} onClick={p.prev} disabled={!p.hasPrev && time <= 3} aria-label={t("player.previous")} title={t("player.previous")} data-testid="player-prev">
          <SkipBack size={16} />
        </button>
        <button type="button" className={btn} onClick={p.toggle} aria-label={p.playing ? t("player.pause") : t("player.play")} title={p.playing ? t("player.pause") : t("player.play")} data-testid="player-toggle">
          {p.playing ? <Pause size={16} /> : <Play size={16} />}
        </button>
        <button type="button" className={btn} onClick={p.next} disabled={!p.hasNext} aria-label={t("player.next")} title={t("player.next")} data-testid="player-next">
          <SkipForward size={16} />
        </button>
        <div className="w-40 min-w-0 leading-tight sm:mx-2 sm:w-56" data-testid="player-title">
          <div className="truncate text-sm font-medium">{p.current.title}</div>
          <div className="truncate text-xs text-zinc-500 dark:text-zinc-400">{p.current.album}</div>
        </div>
        <span className="w-10 shrink-0 text-right text-xs tabular-nums text-zinc-500 dark:text-zinc-400" data-testid="player-time">
          {formatDuration(time)}
        </span>
        <input
          type="range"
          className="min-w-10 flex-1 accent-indigo-600"
          min={0}
          max={duration || 1}
          step={0.1}
          value={Math.min(time, duration || 1)}
          aria-label={t("player.seek")}
          data-testid="player-seek"
          onChange={(e) => p.seek(Number(e.target.value))}
        />
        <span className="hidden w-10 shrink-0 text-xs tabular-nums text-zinc-500 sm:block dark:text-zinc-400">{formatDuration(duration)}</span>
        <button type="button"
          className={`${btn} ${p.eqSettings.enabled && p.audioReady ? "text-indigo-700 dark:text-indigo-300" : ""}`}
          onClick={() => setEqOpen(true)} aria-label={t("player.eqTitle")} title={t("player.eqTitle")}
          aria-haspopup="dialog" data-testid="player-eq-open">
          <SlidersHorizontal size={16} />
        </button>
        <button type="button" className={btn} onClick={() => { setRepeatOpen(false); setSpectrumOpen(true); }}
          aria-label={t("spectrum.compare")} title={t("spectrum.compare")} aria-haspopup="dialog" data-testid="player-spectrum-open">
          <ChartNoAxesCombined size={16} />
        </button>
        <button type="button" ref={repeatButton}
          className={`${btn} ${repeatActive ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200" : ""}`}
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
        <button type="button" className={btn} onClick={() => { setLyricsOpen(false); setEqOpen(false); setRepeatOpen(false); setSpectrumOpen(false); p.close(); }} aria-label={t("player.close")} title={t("player.close")} data-testid="player-close">
          <X size={16} />
        </button>
      </div>
      {repeatOpen && (
        <PlayerRepeat key={p.current.id} start={p.repeat.range.start} end={p.repeat.range.end}
          onMarkStart={p.repeat.markStart} onMarkEnd={p.repeat.markEnd} onStart={() => { p.repeat.start(); closeRepeat(); }}
          onClear={p.repeat.clear} onClose={closeRepeat} />
      )}
      {lyricsOpen && <PlayerLyrics item={p.current} time={time} duration={duration} onSeek={p.seek} onClose={closeLyrics} />}
      {eqOpen && (
        <PlayerEqualizer key={playItemAudioUrl(p.current)} sampleRate={p.sampleRate} settings={p.eqSettings} onChange={p.setEqSettings} volume={p.volume} onVolume={p.setVolume}
          available={!p.audioUnavailable} onClose={() => setEqOpen(false)} />
      )}
      {spectrumOpen && (
        <PlayerSpectrumDialog key={playItemAudioUrl(p.current)} url={playItemAudioUrl(p.current)}
          item={p.current} playback={p} time={time} duration={duration} onClose={() => setSpectrumOpen(false)} />
      )}
    </div>
  );
}

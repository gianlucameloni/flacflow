import { useEffect } from "react";
import type { PlayItem } from "./playQueue";

interface MediaPlayback {
  current: PlayItem | null;
  playing: boolean;
  playbackRate: number;
  time: number;
  duration: number;
  resume: () => void;
  pause: () => void;
  seek: (time: number) => void;
  now: () => number;
  prev: () => void;
  next: () => void;
  hasPrev: boolean;
  hasNext: boolean;
}

export function useMediaSession({ current, playing, playbackRate, time, duration, resume, pause, seek, now,
  prev, next, hasPrev, hasNext }: MediaPlayback) {
  const session = typeof navigator === "undefined" ? undefined : navigator.mediaSession;
  const hasTrack = current !== null;

  useEffect(() => {
    if (!session || typeof MediaMetadata === "undefined") return;
    session.metadata = current ? new MediaMetadata({
      title: current.title, artist: current.artist ?? "", album: current.album,
      artwork: current.coverUrl ? [{ src: new URL(current.coverUrl, document.baseURI).href }] : [],
    }) : null;
    return () => { session.metadata = null; };
  }, [session, current]);

  useEffect(() => {
    if (session) session.playbackState = hasTrack ? playing ? "playing" : "paused" : "none";
  }, [session, hasTrack, playing]);

  useEffect(() => {
    if (!session || !hasTrack) return;
    const handlers: Partial<Record<MediaSessionAction, MediaSessionActionHandler>> = {
      play: resume, pause, stop: pause,
      seekto: ({ seekTime }) => { if (seekTime !== undefined) seek(seekTime); },
      seekbackward: ({ seekOffset }) => seek(now() - (seekOffset ?? 10)),
      seekforward: ({ seekOffset }) => seek(now() + (seekOffset ?? 10)),
    };
    if (hasPrev) handlers.previoustrack = prev;
    if (hasNext) handlers.nexttrack = next;
    const registered: MediaSessionAction[] = [];
    for (const [action, handler] of Object.entries(handlers)) {
      try {
        session.setActionHandler(action as MediaSessionAction, handler);
        registered.push(action as MediaSessionAction);
      } catch {
        // Browsers need only support a subset of the actions.
      }
    }
    return () => { for (const action of registered) session.setActionHandler(action, null); };
  }, [session, hasTrack, resume, pause, seek, now, prev, next, hasPrev, hasNext]);

  useEffect(() => {
    if (!session?.setPositionState) return;
    if (hasTrack && Number.isFinite(duration) && duration > 0) {
      session.setPositionState({ duration, playbackRate, position: Math.max(0, Math.min(time, duration)) });
    } else session.setPositionState();
  }, [session, hasTrack, time, duration, playbackRate]);
}

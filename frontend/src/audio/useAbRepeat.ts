import { type RefObject, useCallback, useEffect, useMemo, useRef, useState } from "react";

type RepeatSource = EventTarget & Pick<HTMLAudioElement, "currentTime" | "duration" | "ended" | "paused" | "seeking" | "playbackRate">;
type RepeatRange = { start: number | null; end: number | null; active: boolean };

export type RepeatError = "not-ready" | "too-short";
const EMPTY_RANGE: RepeatRange = { start: null, end: null, active: false };
const MIN_REPEAT_MS = 500;

function position(audio: RepeatSource | null): number | null {
  if (!audio || !Number.isFinite(audio.duration) || audio.duration <= 0) return null;
  return Math.round(audio.currentTime * 1000) / 1000;
}

export function useAbRepeat(audio: RefObject<RepeatSource | null>) {
  const [range, setRange] = useState<RepeatRange>(EMPTY_RANGE);
  const current = useRef<RepeatRange>(EMPTY_RANGE);
  const update = useCallback((next: RepeatRange) => {
    current.current = next;
    setRange(next);
  }, []);

  const clear = useCallback(() => update(EMPTY_RANGE), [update]);
  const stop = useCallback(() => {
    if (current.current.active) update({ ...current.current, active: false });
  }, [update]);

  const markStart = useCallback(() => {
    const start = position(audio.current);
    if (start === null) return "not-ready" as const;
    update({ start, end: null, active: false });
  }, [audio, update]);

  const markEnd = useCallback(() => {
    const end = position(audio.current);
    if (end === null) return "not-ready" as const;
    const { start } = current.current;
    if (start === null || Math.round((end - start) * 1000) < MIN_REPEAT_MS) return "too-short" as const;
    update({ start, end, active: false });
  }, [audio, update]);

  const start = useCallback(() => {
    const a = audio.current;
    const range = current.current;
    if (!a || range.start === null || range.end === null || !Number.isFinite(a.duration)) return;
    if (range.start >= a.duration) return;
    update({ ...range, active: true });
    a.currentTime = range.start;
  }, [audio, update]);

  const beforeSeek = useCallback((time: number) => {
    const { active, start, end } = current.current;
    if (active && start !== null && end !== null && (time < start || time >= end)) stop();
  }, [stop]);

  // A range near the end can reach the media element's native ended event before the timer.
  const restartAtEnd = useCallback(() => {
    const a = audio.current;
    const { active, start } = current.current;
    if (!a || !active || start === null || start >= a.duration) return false;
    a.currentTime = start;
    return true;
  }, [audio]);

  useEffect(() => {
    const a = audio.current;
    if (!range.active || !a) return;
    let timer: number | undefined;
    const check = () => {
      window.clearTimeout(timer);
      const { active, start, end } = current.current;
      if (!active || start === null || end === null || a.paused || a.ended || a.seeking || a.playbackRate <= 0) return;
      const left = end - a.currentTime;
      if (left <= 0) {
        a.currentTime = start;
        return;
      }
      // Media timeupdate events can be several hundred ms apart. Schedule the boundary
      // between events and check the media clock again if buffering delayed playback.
      timer = window.setTimeout(check, Math.max(12, 1000 * left / a.playbackRate));
    };
    const events = ["playing", "pause", "seeking", "seeked", "ratechange", "timeupdate"];
    for (const event of events) a.addEventListener(event, check);
    check();
    return () => {
      window.clearTimeout(timer);
      for (const event of events) a.removeEventListener(event, check);
    };
  }, [audio, range.active]);

  const controls = useMemo(() => ({ range, clear, stop, markStart, markEnd, start }), [range, clear, stop, markStart, markEnd, start]);
  return { controls, beforeSeek, restartAtEnd };
}

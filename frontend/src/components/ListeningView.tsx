import { useEffect, useRef, useState } from "react";
import { usePlayer } from "./Player";

export function useListeningView(playing: boolean) {
  const [full, setFull] = useState(false);
  const [idle, setIdle] = useState(false);
  const ownsScreen = useRef(false);
  useEffect(() => {
    const changed = () => {
      if (!ownsScreen.current) return;
      if (document.fullscreenElement) {
        // WebKit can put the fullscreen root above an already open modal.
        const dialog = document.querySelector<HTMLDialogElement>("dialog.np-dialog[open]");
        if (dialog && !dialog.contains(document.elementFromPoint(innerWidth / 2, innerHeight / 2))) {
          dialog.close();
          dialog.showModal();
        }
      } else {
        ownsScreen.current = false;
        setFull(false);
      }
    };
    document.addEventListener("fullscreenchange", changed);
    return () => {
      document.removeEventListener("fullscreenchange", changed);
      if (ownsScreen.current && document.fullscreenElement) void document.exitFullscreen();
    };
  }, []);
  useEffect(() => {
    if (!full || !playing) { setIdle(false); return; }
    let timer: number;
    const wake = () => {
      setIdle(false);
      clearTimeout(timer);
      timer = window.setTimeout(() => setIdle(true), 3500);
    };
    const events = ["pointermove", "pointerdown", "keydown", "focusin"];
    events.forEach(event => document.addEventListener(event, wake));
    wake();
    return () => {
      clearTimeout(timer);
      events.forEach(event => document.removeEventListener(event, wake));
    };
  }, [full, playing]);
  function toggle() {
    if (!full && document.fullscreenEnabled && !document.fullscreenElement) {
      ownsScreen.current = true;
      void document.documentElement.requestFullscreen().catch(() => { ownsScreen.current = false; });
    } else if (full && ownsScreen.current && document.fullscreenElement) {
      void document.exitFullscreen();
    }
    setFull(!full);
  }
  return { full, idle, toggle };
}

export function LiveSpectrum() {
  const { monitorOutput, sampleRate, playing, current } = usePlayer();
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx || !sampleRate || !playing) return;
    const tap = monitorOutput(current?.channels ?? 2);
    if (!tap) return;
    const bins = new Uint8Array(8192);
    const color = getComputedStyle(ctx.canvas).color;
    const timer = window.setInterval(() => {
      tap.spectrum(bins);
      ctx.clearRect(0, 0, 640, 80);
      ctx.fillStyle = color;
      let start = 1;
      for (let i = 0; i < 80; i++) {
        const end = Math.min(bins.length, Math.ceil(20 * 1000 ** ((i + 1) / 80) * 16384 / sampleRate));
        let level = bins[Math.min(start, bins.length - 1)]!;
        for (let j = start; j < end; j++) level = Math.max(level, bins[j]!);
        ctx.fillRect(i * 8, 80, 5, -level / 3.2);
        start = end;
      }
    }, 50);
    return () => { clearInterval(timer); tap.disconnect(); ctx.clearRect(0, 0, 640, 80); };
  }, [current, monitorOutput, playing, sampleRate]);
  return <canvas aria-hidden ref={canvas} width="640" height="80" className="w-full text-(--accent)" />;
}

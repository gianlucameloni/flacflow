import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { createLiveEqualizer, DEFAULT_EQ, type EqSettings, type ListenMode } from "./equalizer";

export function usePlayerEqualizer(audio: RefObject<HTMLAudioElement | null>) {
  const [eqSettings, updateEqSettings] = useState<EqSettings>(DEFAULT_EQ);
  const [listenMode, setListenMode] = useState<ListenMode>("normal");
  const [volume, setVolume] = useState(1);
  const [sampleRate, setSampleRate] = useState<number | null>(null);
  const [audioUnavailable, setAudioUnavailable] = useState(typeof AudioContext === "undefined");
  const context = useRef<AudioContext | null>(null);
  const graph = useRef<ReturnType<typeof createLiveEqualizer> | null>(null);
  const values = useRef({ eqSettings, listenMode, volume });
  values.current = { eqSettings, listenMode, volume };

  const setEqSettings = useCallback((settings: EqSettings) => {
    updateEqSettings(settings);
    if (!settings.enabled) setListenMode("normal");
  }, []);

  // Run from the gesture that starts or resumes the player. Keep native playback until the
  // context is running, since attaching a media source reroutes the element permanently.
  const resumeAudio = useCallback(() => {
    const element = audio.current;
    if (!element || audioUnavailable) return;
    let ctx: AudioContext | undefined;
    try {
      ctx = context.current ?? new AudioContext();
      context.current = ctx;
    } catch {
      setAudioUnavailable(true);
      return;
    }
    const currentContext = ctx;
    const attach = () => {
      if (context.current !== currentContext || graph.current || currentContext.state !== "running") return;
      try {
        const live = createLiveEqualizer(currentContext);
        const { eqSettings: settings, listenMode: mode, volume: level } = values.current;
        live.configure(settings, mode, level, false);
        live.attach(element);
        element.volume = 1;
        graph.current = live;
        setSampleRate(currentContext.sampleRate);
      } catch {
        if (context.current === currentContext) {
          context.current = null;
          void currentContext.close().catch(() => undefined);
          setAudioUnavailable(true);
        }
      }
    };
    if (currentContext.state === "running") attach();
    else void currentContext.resume().then(attach).catch(() => {
      if (context.current === currentContext && !graph.current) {
        context.current = null;
        void currentContext.close().catch(() => undefined);
        setAudioUnavailable(true);
      }
    });
  }, [audio, audioUnavailable]);

  useEffect(() => {
    if (graph.current) graph.current.configure(eqSettings, listenMode, volume);
    else if (audio.current) audio.current.volume = volume;
  }, [audio, eqSettings, listenMode, volume]);

  useEffect(() => () => {
    const ctx = context.current;
    context.current = null;
    graph.current = null;
    if (ctx) void ctx.close().catch(() => undefined);
  }, []);

  return {
    eqSettings, setEqSettings, listenMode, setListenMode, volume, setVolume,
    sampleRate, audioReady: sampleRate !== null, audioUnavailable, resumeAudio,
  };
}

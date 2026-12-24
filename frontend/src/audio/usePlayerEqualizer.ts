import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { createLiveEqualizer, DEFAULT_EQ, type EqSettings, type ListenMode } from "./equalizer";

export function usePlayerEqualizer(audio: RefObject<HTMLAudioElement | null>) {
  const [eqSettings, updateEqSettings] = useState<EqSettings>(DEFAULT_EQ);
  const [listenMode, setListenMode] = useState<ListenMode>("normal");
  const [volume, setVolume] = useState(1);
  const [, setLastAttached] = useState<HTMLAudioElement | null>(null);
  const [audioUnavailable, setAudioUnavailable] = useState(typeof AudioContext === "undefined");
  const context = useRef<AudioContext | null>(null);
  const graph = useRef<ReturnType<typeof createLiveEqualizer> | null>(null);
  const attached = useRef(new WeakSet<HTMLAudioElement>());
  const playbackGain = useRef(1);
  const values = useRef({ eqSettings, listenMode, volume });
  values.current = { eqSettings, listenMode, volume };

  const setEqSettings = useCallback((settings: EqSettings) => {
    updateEqSettings(settings);
    if (!settings.enabled) setListenMode("normal");
  }, []);

  // Run from the gesture that starts or resumes the player. Keep native playback until the
  // context is running, since attaching a media source reroutes the element permanently.
  const resumeAudio = useCallback(() => {
    if (!audio.current || audioUnavailable) return;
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
      const element = audio.current;
      if (!element || context.current !== currentContext || attached.current.has(element) || currentContext.state !== "running") return;
      try {
        const live = graph.current ?? createLiveEqualizer(currentContext);
        const { eqSettings: settings, listenMode: mode, volume: level } = values.current;
        live.configure(settings, mode, level * playbackGain.current, false);
        live.attach(element);
        attached.current.add(element);
        element.volume = 1;
        graph.current = live;
        setLastAttached(element);
      } catch {
        element.volume = Math.min(1, values.current.volume * playbackGain.current);
        if (context.current === currentContext && !graph.current) {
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

  const setPlaybackGain = useCallback((gain: number, smooth = true) => {
    playbackGain.current = gain;
    const element = audio.current;
    const level = values.current.volume * gain;
    if (graph.current) graph.current.configure(values.current.eqSettings, values.current.listenMode, level, smooth);
    if (element && !attached.current.has(element)) element.volume = Math.min(1, level);
  }, [audio]);

  useEffect(() => {
    setPlaybackGain(playbackGain.current);
  }, [eqSettings, listenMode, volume, setPlaybackGain]);

  useEffect(() => () => {
    const ctx = context.current;
    context.current = null;
    graph.current = null;
    attached.current = new WeakSet();
    if (ctx) void ctx.close().catch(() => undefined);
  }, []);

  const bufferOutput = useCallback(async () => {
    resumeAudio();
    const ctx = context.current;
    if (!ctx) throw new Error();
    if (ctx.state !== "running") await ctx.resume();
    const live = graph.current;
    if (!live || ctx.state !== "running") throw new Error();
    return { context: ctx, connect: live.connect };
  }, [resumeAudio]);

  const monitorEq = useCallback((channels:number,size:number)=>graph.current?.monitorEq(channels,size),[]);
  const monitorOutput = useCallback((channels: number) => graph.current?.monitorOutput(channels), []);
  const sampleRate = audio.current && attached.current.has(audio.current) ? context.current?.sampleRate ?? null : null;
  return {
    eqSettings, setEqSettings, listenMode, setListenMode, volume, setVolume,
    sampleRate, audioReady: sampleRate !== null, audioUnavailable, resumeAudio, bufferOutput, setPlaybackGain, monitorOutput, monitorEq,
  };
}

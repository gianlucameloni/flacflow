import { RotateCw } from "lucide-react";
import { type Ref, useImperativeHandle, useEffect, useLayoutEffect, useRef, useState } from "react";
import { effectiveListenMode, type EqSettings, type ListenMode } from "../audio/equalizer";
import { PlayerDynamics } from "./PlayerDynamics";
import { SpectrumViews } from "./SpectrumViews";
import { analyzePlayerSpectra, loadSpectrumSource, SpectrumPreviewTooLarge, spectrumWindow, type PlayerSpectra, type SpectrumSource } from "../audio/spectrumSource";
import { labelMap, useT } from "../i18n";
import { formatDuration } from "../lib";
import type { PlayItem } from "./Player";
import { Button } from "./ui/Button";

type Panel = Exclude<ListenMode, "normal">;
const PANELS: Panel[] = ["original", "equalized", "difference"];
const NAMES = labelMap<Panel>("spectrumSignal");
const WINDOW_EDGE_TOLERANCE = 0.05;

interface SpectrumRequest {
  at?: number;
}

function coversTime({ start, end }: { start: number; end: number }, time: number) {
  return time >= start - WINDOW_EDGE_TOLERANCE && time <= end + WINDOW_EDGE_TOLERANCE;
}

interface Playback {
  eqSettings: EqSettings;
  sampleRate: number | null;
  audioReady: boolean;
  audioUnavailable: boolean;
  listenMode: ListenMode;
  playing: boolean;
  setListenMode: (listenMode: ListenMode) => void;
  seek: (time: number) => void;
  now: () => number;
  toggle: () => void;
}

interface Props {
  item: PlayItem;
  url: string;
  playback: Playback;
  time: number;
  duration: number;
  openEq: () => void;
  seekRef: Ref<(at: number) => void>;
}

export function PlayerSpectrum({ item, url, playback, time, duration, openEq, seekRef }: Props) {
  const t = useT();
  const { audioReady, audioUnavailable, eqSettings, seek, now, setListenMode, listenMode, playing, toggle } = playback;
  // A restored queue has no live audio context until the first Play.
  const sampleRate = playback.sampleRate ?? (item.sampleRate && item.sampleRate >= 8000 && item.sampleRate <= 192000 ? item.sampleRate : 48000);
  const trackDuration = duration > 0 ? duration : item.duration;
  const [wet,setWet]=useState(false);
  const [dynamics,setDynamics]=useState(false);
  const [request, setRequest] = useState<SpectrumRequest>({});
  const [loaded, setLoaded] = useState<{ request: SpectrumRequest; source: SpectrumSource } | null>(null);
  const [rendered, setRendered] = useState<{ request: SpectrumRequest; settings: EqSettings; result: PlayerSpectra } | null>(null);
  const [loadError, setLoadError] = useState<"decode" | "large" | null>(null);
  const [analysisError, setAnalysisError] = useState(false);
  const plot = useRef<HTMLDivElement>(null);
  const source = loaded?.request === request ? loaded.source : null;
  const result = rendered?.settings.enabled === eqSettings.enabled ? rendered.result : undefined;
  const pending = rendered?.request !== request || rendered.settings !== eqSettings;

  useEffect(() => () => setListenMode("normal"), [setListenMode]);
  useEffect(() => {
    const ctl = new AbortController();
    setLoadError(null);
    setAnalysisError(false);
    setLoaded(null);
    void loadSpectrumSource({
      url, rate: sampleRate, duration: trackDuration, channels: item.channels,
      sourceRate: item.sampleRate, size: item.size, at: request.at ?? now(), useWindow: request.at !== undefined,
    }, ctl.signal).then((value) => {
      if (!ctl.signal.aborted) setLoaded({ request, source: value });
    }, (error) => {
      if (!ctl.signal.aborted) setLoadError(error instanceof SpectrumPreviewTooLarge ? "large" : "decode");
    });
    return () => ctl.abort();
  }, [url, item.channels, item.sampleRate, item.size, sampleRate, trackDuration, request, now]);

  useEffect(() => {
    if (!source) return;
    const ctl = new AbortController();
    setAnalysisError(false);
    void analyzePlayerSpectra(source, eqSettings, ctl.signal).then((value) => {
      if (!ctl.signal.aborted) setRendered({ request, settings: eqSettings, result: value });
    }, () => {
      if (!ctl.signal.aborted) setAnalysisError(true);
    });
    return () => ctl.abort();
  }, [source, eqSettings, request]);

  useEffect(() => {
    if (!result?.windowed || pending || loadError || analysisError) return;
    const outside = !coversTime(result, time);
    const lead = Math.min(4, (result.end - result.start) / 4);
    const nearEnd = time >= result.end - lead && result.end < trackDuration - WINDOW_EDGE_TOLERANCE;
    if (!outside && !(playing && nearEnd)) return;
    // Load the next overlapping window while the cursor is still in the displayed window.
    const at = outside ? time : result.end;
    const next = spectrumWindow(at, trackDuration, sampleRate, item.channels);
    if (Math.abs(next.start - result.start) > WINDOW_EDGE_TOLERANCE) setRequest({ at });
  }, [result, pending, loadError, analysisError, sampleRate, item.channels, trackDuration, playing, time]);

  const pausedTime = playing ? undefined : time;
  useLayoutEffect(() => {
    const el = plot.current;
    if (!result || !el) return;
    const { start, end } = result;
    let frame = 0;
    const draw = () => {
      const current = pausedTime ?? now();
      const fraction = (current - start) / (end - start);
      el.style.setProperty("--spectrum-position", `${100 * Math.max(0, Math.min(1, fraction))}%`);
      el.style.setProperty("--spectrum-cursor", coversTime(result, current) ? "1" : "0");
      if (playing) frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [result, dynamics, now, playing, pausedTime]);

  const active = effectiveListenMode(eqSettings.enabled, listenMode);
  const error = audioUnavailable ? t("player.eqUnavailable")
    : loadError === "large" ? t("spectrum.previewTooLarge")
      : loadError || analysisError ? t("spectrum.failed") : null;
  const listen = (mode: Panel) => {
    setListenMode(mode);
    if (!playing) toggle();
  };
  const seekTo = (at: number) => {
    seek(at);
    if (!result?.windowed) return;
    const range = pending && !error && request.at !== undefined
      ? spectrumWindow(request.at, trackDuration, sampleRate, item.channels)
      : result;
    if (!coversTime(range, at)) setRequest({ at });
  };

  useImperativeHandle(seekRef, () => seekTo);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("spectrum.listen")}>
        {PANELS.map((mode) => (
          <Button
            key={mode}
            size="sm"
            variant={active === mode ? "primary" : "secondary"}
            disabled={!audioReady || (!eqSettings.enabled && mode !== "original")}
            aria-pressed={active === mode}
            onClick={() => listen(mode)}
            data-testid={`spectrum-listen-${mode}`}
          >
            {NAMES[mode]}
          </Button>
        ))}
        {eqSettings.enabled && <Button size="sm" onClick={openEq}>{t("comparison.edit")}</Button>}
        {!audioUnavailable && !eqSettings.enabled && <>
          <span role="status" className="text-xs text-zinc-500 dark:text-zinc-400">{t("spectrum.eqBypassed")}</span>
          <button type="button" className="text-xs underline underline-offset-2" onClick={openEq}>{t("player.enableEq")}</button>
        </>}
        {active === "difference" && <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("spectrum.differenceMonitor")}</span>}
      </div>
      {error ? (
        <div className="flex flex-wrap items-center gap-2 text-sm" role="status" data-testid="spectrum-error">
          <span>{error}</span>
          {!audioUnavailable && loadError !== "large" && (
            <Button size="sm" onClick={() => setRequest({ at: request.at === undefined ? undefined : now() })}>{t("common.retry")}</Button>
          )}
        </div>
      ) : !result ? (
        <p role="status" className="text-sm text-zinc-500 dark:text-zinc-400">
          {t(source ? "spectrum.calculating" : "spectrum.reading")}
        </p>
      ) : null}
      {result && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-x-2 text-zinc-500 dark:text-zinc-400">
              <span>{result.windowed ? t("spectrum.windowRange", { from: formatDuration(result.start), to: formatDuration(result.end) }) : t("spectrum.wholeTrack")}</span>
              {pending && !error && <span role="status">{t("spectrum.updating")}</span>}
            </div>
            {result.windowed && (
              <Button size="sm" icon={RotateCw} onClick={() => setRequest({ at: now() })} data-testid="spectrum-refresh">
                {t("spectrum.windowAtPlayhead")}
              </Button>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" aria-pressed={!dynamics} variant={!dynamics?"primary":"secondary"} onClick={()=>setDynamics(false)}>{t("workspace.spectrogram")}</Button>
            <Button size="sm" aria-pressed={dynamics} variant={dynamics?"primary":"secondary"} onClick={()=>setDynamics(true)}>{t("dynamics.title")}</Button>
          </div>
          {dynamics ? source && !pending && <PlayerDynamics wet={wet} setWet={setWet} source={source} settings={eqSettings} time={time} seek={seekTo} /> : <>
          <SpectrumViews spectra={result} enabled={eqSettings.enabled} preamp={rendered?.settings.preampDb ?? 0} plot={plot} seek={seekTo} />
          <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("player.seekHint")}</p>
          </>}
        </>
      )}
    </div>
  );
}

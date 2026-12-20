import { PlayerSeek } from "./PlayerSeek";
import { Pause, Play, RotateCw } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { effectiveListenMode, type EqSettings, type ListenMode } from "../audio/equalizer";
import { frequencyAt, HIGH_DB, LOW_DB, type SpectrumGrid } from "../audio/spectrum";
import { analyzePlayerSpectra, loadSpectrumSource, SpectrumPreviewTooLarge, spectrumWindow, type PlayerSpectra, type SpectrumSource } from "../audio/spectrumSource";
import { fmtNumber, labelMap, useT } from "../i18n";
import { formatDuration } from "../lib";
import type { PlayItem } from "./Player";
import { SpectrumDetails } from "./SpectrumDetails";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

type Panel = Exclude<ListenMode, "normal">;
const PANELS: Panel[] = ["original", "equalized", "difference"];
const NAMES = labelMap<Panel>("spectrumSignal");
const PALETTE = [
  [10, 15, 29], [28, 37, 87], [77, 52, 138], [154, 68, 148],
  [217, 101, 111], [251, 169, 99], [255, 242, 171],
] as const;
const GRADIENT = `linear-gradient(to right, ${PALETTE.map((c) => `rgb(${c.join(" ")})`).join(", ")})`; // i18n-ignore (CSS)
const TIME_TICKS = [0, 0.25, 0.5, 0.75, 1];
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
  onClose: () => void;
}

export function PlayerSpectrumDialog({ item, url, playback, time, duration, openEq, onClose }: Props) {
  const t = useT();
  const { audioReady, audioUnavailable, eqSettings, seek, now, setListenMode, listenMode, playing, toggle } = playback;
  // A restored queue has no live audio context until the first Play.
  const sampleRate = playback.sampleRate ?? (item.sampleRate && item.sampleRate >= 8000 && item.sampleRate <= 192000 ? item.sampleRate : 48000);
  const trackDuration = duration > 0 ? duration : item.duration;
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
  }, [result, now, playing, pausedTime]);

  const active = effectiveListenMode(eqSettings.enabled, listenMode);
  const error = audioUnavailable ? t("player.eqUnavailable")
    : loadError === "large" ? t("spectrum.previewTooLarge")
      : loadError || analysisError ? t("spectrum.failed") : null;
  const seekMax = Math.max(duration || trackDuration, 0.1);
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

  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={t(eqSettings.enabled ? "spectrum.compare" : "workspace.spectrogram")}
      subtitle={item.title}
      testId="player-spectrum-dialog"
      footer={<Button onClick={onClose}>{t("common.close")}</Button>}
    >
      <div className="flex items-center gap-2">
        <Button size="sm" icon={playing ? Pause : Play} iconOnly label={t(playing ? "player.pause" : "player.play")} onClick={toggle} />
        <PlayerSeek time={time} duration={seekMax} step={0.05} onSeek={seekTo} className="min-w-0" testId="spectrum-seek" />
        <span className="text-xs tabular-nums text-zinc-500 dark:text-zinc-400">
          {formatDuration(time)} / {formatDuration(seekMax)}
        </span>
      </div>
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
        {!audioUnavailable && !eqSettings.enabled && <>
          <span role="status" className="text-xs text-zinc-500 dark:text-zinc-400">{t("spectrum.eqBypassed")}</span>
          <button type="button" className="text-xs underline underline-offset-2" aria-haspopup="dialog" onClick={openEq}>{t("player.enableEq")}</button>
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
            <SpectrumLegend />
            {result.windowed && (
              <Button size="sm" icon={RotateCw} onClick={() => setRequest({ at: now() })} data-testid="spectrum-refresh">
                {t("spectrum.windowAtPlayhead")}
              </Button>
            )}
          </div>
          <div ref={plot} className="space-y-2" data-testid="spectrum-plots">
            {PANELS.slice(0, eqSettings.enabled ? PANELS.length : 1).map((pane, i) => (
              <SpectrumPlot key={pane} pane={pane} levels={result.planes[i]!} spectra={result} eqEnabled={eqSettings.enabled} seek={seekTo} />
            ))}
            <div className="ml-14 flex justify-between text-xs tabular-nums text-zinc-600 dark:text-zinc-300" data-testid="spectrum-time-axis">
              {TIME_TICKS.map((fraction) => {
                const seconds = result.start + fraction * (result.end - result.start);
                return <span key={fraction}>{result.end - result.start < 10 ? t("spectrum.seconds", { n: fmtNumber(seconds, 1) }) : formatDuration(seconds)}</span>;
              })}
            </div>
          </div>
          <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("player.seekHint")}</p>
        </>
      )}
    </Dialog>
  );
}

function SpectrumLegend() {
  const t = useT();
  return (
    <div className="flex items-center gap-2 tabular-nums text-zinc-600 dark:text-zinc-300" data-testid="spectrum-dbfs">
      <span>{LOW_DB}</span>
      <span aria-hidden className="h-2 w-24 rounded-sm" style={{ background: GRADIENT }} />
      <span>{t("spectrum.dbfs", { n: HIGH_DB })}</span>
    </div>
  );
}

function frequencyText(hz: number) {
  return hz >= 1000 ? `${fmtNumber(hz / 1000, hz % 1000 ? 2 : 0)} kHz` : `${fmtNumber(hz, 0)} Hz`;
}

function SpectrumPlot({ pane, levels, spectra, eqEnabled, seek }: {
  pane: Panel;
  levels: Float32Array;
  spectra: PlayerSpectra;
  eqEnabled: boolean;
  seek: (time: number) => void;
}) {
  const t = useT();
  const canvas = useRef<HTMLCanvasElement>(null);
  const { grid, start, end, frames, channels, leadIn } = spectra;
  const { sampleRate, fftSize, minHz, maxHz } = grid;
  const silent = useMemo(() => levels.every((x) => x <= LOW_DB), [levels]);
  const name = NAMES[pane];
  const method = pane === "original" ? t("spectrum.methodOriginal")
    : pane === "difference" ? t("spectrum.methodDifference") : t("spectrum.methodEqualized");
  const rows: [string, string][] = [
    [t("spectrum.signal"), method],
    [t("spectrum.time"), t("spectrum.dspTime", { from: fmtNumber(start, 3), to: fmtNumber(end, 3), frames: fmtNumber(frames) })],
    [t("spectrum.format"), t("spectrum.dspFormat", { rate: fmtNumber(sampleRate), channels: fmtNumber(channels) })],
    [t("spectrum.fft"), t("spectrum.dspFft", {
      n: fmtNumber(fftSize), window: t("spectrum.hannPeriodic"),
      ms: fmtNumber(1000 * fftSize / sampleRate, 2), bin: fmtNumber(sampleRate / fftSize, 2),
    })],
    [t("spectrum.hop"), t("spectrum.dspHop", { ms: fmtNumber(1000 * frames / (grid.width * sampleRate), 2), columns: fmtNumber(grid.width) })],
    [t("spectrum.frequency"), t("spectrum.dspLogFrequency", { min: frequencyText(minHz), max: frequencyText(maxHz) })],
    [t("spectrum.scale"), t("spectrum.dspScale", { low: LOW_DB, high: HIGH_DB })],
    ...(leadIn ? [[t("spectrum.leadIn"), t("spectrum.dspLeadIn", { seconds: fmtNumber(leadIn, 2) })] as [string, string]] : []),
  ];

  useLayoutEffect(() => drawSpectrum(canvas.current, grid, levels), [grid, levels]);

  function seekPlot(e: React.MouseEvent<HTMLButtonElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const fraction = e.detail === 0 ? 0.5 : Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    seek(start + fraction * (end - start));
  }
  const ticks = [1, 0.67, 0.33, 0].map((fraction) => ({ fraction, hz: frequencyAt(grid, fraction) }));
  return (
    <section aria-label={name} data-testid={`spectrum-${pane}`}>
      <div className="flex items-center gap-1">
        <h3 className="text-sm font-medium">{name}</h3>
        <SpectrumDetails name={name} rows={rows} />
        {silent && <span className="ml-1 text-xs text-zinc-500 dark:text-zinc-400">{t("spectrum.belowScale")}</span>}
      </div>
      <div className="grid grid-cols-[3.5rem_minmax(0,1fr)] items-stretch">
        <div className="relative select-none text-[10px] tabular-nums text-zinc-600 dark:text-zinc-300" aria-hidden>
          {ticks.map(({ fraction, hz }) => (
            <span key={fraction} className="absolute right-1 -translate-y-1/2" style={{ top: `${Math.max(5, Math.min(95, 100 * (1 - fraction)))}%` }}>
              {frequencyText(hz)}
            </span>
          ))}
        </div>
        <button
          type="button"
          className={`relative ${eqEnabled ? "h-[clamp(4.5rem,calc(29dvh_-_8rem),10rem)]" : "h-[clamp(10rem,50dvh,30rem)]"} cursor-crosshair overflow-hidden rounded-sm bg-[#0a0f1d] focus-visible:ring-2 focus-visible:ring-indigo-500`}
          aria-label={t("spectrum.seekPlot", { name })}
          onClick={seekPlot}
          data-testid="spectrum-plot"
        >
          <canvas ref={canvas} width={grid.width} height={grid.height} className="absolute inset-0 size-full" aria-hidden />
          {ticks.slice(1, -1).map(({ fraction }) => (
            <span key={fraction} className="pointer-events-none absolute inset-x-0 border-t border-dashed border-white/25" style={{ top: `${100 * (1 - fraction)}%` }} />
          ))}
          <span
            aria-hidden
            className="pointer-events-none absolute inset-y-0 w-px bg-white shadow-[0_0_3px_#000]"
            style={{ left: "var(--spectrum-position, 0%)", opacity: "var(--spectrum-cursor, 0)" }}
          />
        </button>
      </div>
    </section>
  );
}

function drawSpectrum(canvas: HTMLCanvasElement | null, grid: SpectrumGrid, levels: Float32Array) {
  const context = canvas?.getContext("2d");
  if (!context) return;
  const { width, height } = grid;
  const image = context.createImageData(width, height);
  for (let x = 0; x < width; x += 1) {
    for (let y = 0; y < height; y += 1) {
      const db = levels[x * height + height - y - 1]!;
      const stop = (PALETTE.length - 1) * (db - LOW_DB) / (HIGH_DB - LOW_DB);
      const i = Math.floor(stop);
      const left = PALETTE[i]!;
      const right = PALETTE[Math.min(i + 1, PALETTE.length - 1)]!;
      const index = (y * width + x) * 4;
      for (let c = 0; c < 3; c += 1) image.data[index + c] = left[c]! + (right[c]! - left[c]!) * (stop - i);
      image.data[index + 3] = 255;
    }
  }
  context.putImageData(image, 0, 0);
}

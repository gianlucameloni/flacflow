import { useLayoutEffect, useMemo, useRef, useState, type Ref } from "react";
import { frequencyAt, LOW_DB } from "../audio/spectrum";
import {
  changes,
  displayScale,
  intensity,
  meanPath,
  pixel,
  range,
  tilt,
  variation,
  views,
  type Scale,
  type View,
} from "../audio/spectrumDisplay";
import type { PlayerSpectra } from "../audio/spectrumSource";
import { fmtNumber, labelMap, useT } from "../i18n";
import { formatDuration } from "../lib";
import { SpectrumDetails } from "./SpectrumDetails";

const PANELS = ["original", "equalized", "difference"] as const;
type Panel = (typeof PANELS)[number];
const NAMES = labelMap<Panel>("spectrumSignal");
const key = "flacflow.spectrum.view";
const gradient = (colors: string[]) => `linear-gradient(to right, ${colors.join(",")})`; // i18n-ignore (CSS)

function savedView(): View {
  try {
    const saved = localStorage.getItem(key);
    return views.find((v) => v === saved) ?? "compare";
  } catch {
    return "compare";
  }
}

interface Point {
  column: number;
  row: number;
}
interface Region {
  first: number;
  count: number;
}
interface Props {
  spectra: PlayerSpectra;
  enabled: boolean;
  preamp: number;
  plot: Ref<HTMLDivElement>;
  playbackTime?: () => number;
  seek: (time: number) => void;
}

export function SpectrumViews({ spectra, enabled, preamp, plot, seek, playbackTime }: Props) {
  const t = useT();
  const [choice, choose] = useState(savedView);
  const [compensate, setCompensate] = useState(true);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState(0);
  const [point, inspect] = useState<Point | null>(null);
  const { grid, planes, start, end } = spectra;
  const { width } = grid;
  const view = enabled ? choice : "absolute";
  const compare = view === "compare";
  const correction = compare && compensate ? preamp : 0;
  const scale = useMemo(() => displayScale(grid, planes[0], view, correction), [grid, planes, view, correction]);
  const count = Math.ceil(width / zoom);
  const first = Math.min(offset, width - count);
  const region = useMemo(() => ({ first, count }), [first, count]);
  const cursor = point && point.column >= first && point.column < first + count ? point : null;
  const seconds = (column: number) => start + (column / width) * (end - start);
  const labels = { absolute: t("spectrum.absolute"), contrast: t("spectrum.contrast"), compare: t("spectrum.eqView") };
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        {enabled && (
          <div role="radiogroup" aria-label={t("spectrum.view")} className="flex flex-wrap gap-x-3 gap-y-1">
            {views.map((v) => (
              <label key={v} className="flex cursor-pointer items-center gap-1 py-1">
                <input
                  type="radio"
                  name="spectrum-view"
                  checked={view === v}
                  onChange={() => {
                    choose(v);
                    try {
                      localStorage.setItem(key, v);
                    } catch {
                      /* session only */
                    }
                  }}
                />
                {labels[v]}
              </label>
            ))}
          </div>
        )}
        <label className="flex items-center gap-1">
          {t("spectrum.zoom")}
          <select
            className="select w-auto"
            value={zoom}
            onChange={(e) => {
              const next = Number(e.target.value);
              // Sample once so playback never overrides a manual pan.
              const target = playbackTime && end > start
                ? Math.floor(((playbackTime() - start) / (end - start)) * width)
                : Math.round((cursor?.column ?? first + count / 2) - width / next / 2);
              setZoom(next);
              setOffset(Math.max(0, Math.min(target, width - Math.ceil(width / next))));
            }}
          >
            {[1, 2, 4, 8].map((n) => (
              <option key={n} value={n}>
                {n}×
              </option>
            ))}
          </select>
        </label>
        {zoom > 1 && (
          <input
            type="range"
            aria-label={t("spectrum.pan")}
            min={0}
            max={width - count}
            value={first}
            onChange={(e) => setOffset(Number(e.target.value))}
          />
        )}
        {compare && (
          <label className="flex cursor-pointer items-center gap-1 py-1">
            <input type="checkbox" checked={compensate} onChange={(e) => setCompensate(e.target.checked)} />
            {t("spectrum.compensate", { db: fmtNumber(preamp, 1) })}
          </label>
        )}
        <div className="flex flex-wrap items-center gap-2 tabular-nums" data-testid="spectrum-dbfs">
          <span>{scale.low}</span>
          <span className="h-2 w-24 rounded-chip" style={{ background: gradient(intensity) }} />
          <span>
            {view === "contrast"
              ? t("spectrum.tilt", { high: scale.high, tilt })
              : t("spectrum.dbfs", { n: scale.high })}
          </span>
        </div>
      </div>
      {compare && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {t("spectrum.tint")} <span>−{range}</span>
          <span className="h-2 w-24 rounded-chip" style={{ background: gradient(changes) }} /> +{range} dB
        </div>
      )}
      <div ref={plot} className="space-y-2" data-testid="spectrum-plots">
        {PANELS.slice(0, enabled ? 3 : 1).map((pane) => (
          <SpectrumPlot key={pane} {...{ pane, spectra, scale, region, cursor, inspect, seek }} eqEnabled={enabled} />
        ))}
        <div className="ml-14 flex justify-between text-xs tabular-nums" data-testid="spectrum-time-axis">
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const at = seconds(first + f * count);
            return (
              <span key={f} className={f === 0.25 || f === 0.75 ? "hidden sm:inline" : ""}>
                {seconds(first + count) - seconds(first) < 10
                  ? t("spectrum.seconds", { n: fmtNumber(at, 2) })
                  : formatDuration(at)}
              </span>
            );
          })}
        </div>
      </div>
      <div className="min-h-5 text-xs tabular-nums" data-testid="spectrum-reading">
        {cursor ? (
          <Reading point={cursor} spectra={spectra} enabled={enabled} preamp={preamp} />
        ) : (
          t("spectrum.inspect")
        )}
      </div>
      {compare && <MeanSpectrum {...{ spectra, region, correction }} />}
    </>
  );
}

function Reading({
  point,
  spectra,
  enabled,
  preamp,
}: {
  point: Point;
  spectra: PlayerSpectra;
  enabled: boolean;
  preamp: number;
}) {
  const t = useT();
  const { grid, planes, start, end } = spectra;
  const i = point.column * grid.height + point.row;
  const delta = variation(planes[0][i]!, planes[1][i]!, 0);
  const db = (v: number) => (v > 0 ? "+" : "") + fmtNumber(v, 1);
  return (
    <>
      {fmtNumber(start + ((point.column + 0.5) / grid.width) * (end - start), 3)} s ·{" "}
      {frequencyText(frequencyAt(grid, (point.row + 0.5) / grid.height))}
      {PANELS.slice(0, enabled ? 3 : 1).map((pane, k) => {
        const value = planes[k]![i]!;
        return (
          <span key={pane}>
            {" "}
            · {NAMES[pane]} {value <= LOW_DB ? "≤" : ""}
            {t("spectrum.dbfs", { n: db(value) })}
          </span>
        );
      })}
      {enabled && (
        <>
          {" "}
          · Δ {delta === null ? "—" : db(delta) + " dB"} · {t("spectrum.filters")}{" "}
          {delta === null ? "—" : db(delta - preamp) + " dB"}
        </>
      )}
    </>
  );
}

function MeanSpectrum({ spectra, region, correction }: { spectra: PlayerSpectra; region: Region; correction: number }) {
  const t = useT();
  const { grid, planes } = spectra;
  const paths = useMemo(
    () => [0, 1].map((i) => meanPath(planes[i]!, grid.height, region.first, region.count, i ? correction : 0)),
    [planes, grid, region, correction],
  );
  return (
    <figure className="rounded-panel bg-[#101422] p-2 text-xs text-white">
      <figcaption className="flex flex-wrap gap-x-3">
        {t("spectrum.mean")}
        <span className="text-sky-300">━ {NAMES.original}</span>
        <span className="text-amber-300">┄ {NAMES.equalized}</span>
      </figcaption>
      <div className="flex gap-2">
        <div className="flex flex-col justify-between text-[0.625rem]">
          <span>0</span>
          <span>−48</span>
          <span>−96</span>
        </div>
        <svg
          className="h-24 min-w-0 flex-1"
          viewBox={`0 0 ${grid.height - 1} 96`}
          preserveAspectRatio="none"
          aria-hidden
        >
          <path d="M0 48H256" stroke="#ffffff40" />
          {paths.map((d, i) => (
            <path
              key={PANELS[i]}
              d={d}
              fill="none"
              stroke={i ? "#fcd34d" : "#7dd3fc"}
              strokeWidth="2"
              strokeDasharray={i ? "5 3" : undefined}
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </svg>
      </div>
      <div className="ml-6 flex justify-between">
        {[0, 0.5, 1].map((n) => (
          <span key={n}>{frequencyText(frequencyAt(grid, n))}</span>
        ))}
      </div>
    </figure>
  );
}

function frequencyText(hz: number) {
  return hz >= 1000 ? `${fmtNumber(hz / 1000, hz % 1000 ? 2 : 0)} kHz` : `${fmtNumber(hz, 0)} Hz`;
}

function SpectrumPlot({
  pane,
  scale,
  region,
  cursor,
  inspect,
  spectra,
  eqEnabled,
  seek,
}: {
  pane: Panel;
  scale: Scale;
  region: Region;
  cursor: Point | null;
  inspect: (point: Point) => void;
  spectra: PlayerSpectra;
  eqEnabled: boolean;
  seek: (time: number) => void;
}) {
  const t = useT();
  const canvas = useRef<HTMLCanvasElement>(null);
  const { grid, start, end, frames, channels, leadIn } = spectra;
  const { sampleRate, fftSize, minHz, maxHz } = grid;
  const { first, count } = region;
  const panel = PANELS.indexOf(pane);
  const levels = spectra.planes[panel]!;
  const delta = scale.view === "compare" && pane === "difference";
  const silent = useMemo(() => levels.every((x) => x <= LOW_DB), [levels]);
  const name = delta ? t("spectrum.delta") : NAMES[pane];
  const method = delta
    ? t("spectrum.deltaMethod", { db: fmtNumber(scale.preamp, 1) })
    : pane === "original"
      ? t("spectrum.methodOriginal")
      : pane === "difference"
        ? t("spectrum.methodDifference")
        : t("spectrum.methodEqualized");
  const rows: [string, string][] = [
    [t("spectrum.signal"), method],
    [
      t("spectrum.time"),
      t("spectrum.dspTime", { from: fmtNumber(start, 3), to: fmtNumber(end, 3), frames: fmtNumber(frames) }),
    ],
    [t("spectrum.format"), t("spectrum.dspFormat", { rate: fmtNumber(sampleRate), channels: fmtNumber(channels) })],
    [
      t("spectrum.fft"),
      t("spectrum.dspFft", {
        n: fmtNumber(fftSize),
        window: t("spectrum.hannPeriodic"),
        ms: fmtNumber((1000 * fftSize) / sampleRate, 2),
        bin: fmtNumber(sampleRate / fftSize, 2),
      }),
    ],
    [
      t("spectrum.hop"),
      t("spectrum.dspHop", {
        ms: fmtNumber((1000 * frames) / (grid.width * sampleRate), 2),
        columns: fmtNumber(grid.width),
      }),
    ],
    [t("spectrum.frequency"), t("spectrum.dspLogFrequency", { min: frequencyText(minHz), max: frequencyText(maxHz) })],
    [
      t("spectrum.scale"),
      delta
        ? t("spectrum.deltaScale", { range })
        : scale.view === "contrast"
          ? t("spectrum.tilt", { high: scale.high, tilt })
          : t("spectrum.dspScale", { low: LOW_DB, high: 0 }),
    ],
    ...(leadIn
      ? [[t("spectrum.leadIn"), t("spectrum.dspLeadIn", { seconds: fmtNumber(leadIn, 2) })] as [string, string]]
      : []),
  ];

  useLayoutEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context) return;
    const image = context.createImageData(count, grid.height);
    for (let x = 0; x < count; x++)
      for (let y = 0; y < grid.height; y++) {
        const i = (first + x) * grid.height + grid.height - 1 - y;
        const color = pixel(spectra.planes, panel, i, scale);
        const offset = (y * count + x) * 4;
        for (let c = 0; c < 3; c++) image.data[offset + c] = color[c]!;
        image.data[offset + 3] = 255;
      }
    context.putImageData(image, 0, 0);
  }, [grid, spectra, panel, scale, first, count]);

  function locate(e: React.MouseEvent<HTMLButtonElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const column = first + Math.max(0, Math.min(count - 1, Math.floor((count * (e.clientX - rect.left)) / rect.width)));
    const row = Math.max(
      0,
      Math.min(grid.height - 1, Math.floor((grid.height * (rect.bottom - e.clientY)) / rect.height)),
    );
    return { column, row };
  }
  const center = cursor ?? { column: first + Math.floor(count / 2), row: Math.floor(grid.height / 2) };
  const ticks = [1, 0.67, 0.33, 0].map((fraction) => ({ fraction, hz: frequencyAt(grid, fraction) }));
  return (
    <section aria-label={name} data-testid={`spectrum-${pane}`}>
      <div className="flex items-center gap-1">
        <h3 className="text-sm font-medium">{name}</h3>
        <SpectrumDetails name={name} rows={rows} />
        {silent && !delta && (
          <span className="ml-1 text-xs text-zinc-500 dark:text-zinc-400">{t("spectrum.belowScale")}</span>
        )}
      </div>
      <div className="grid grid-cols-[3.5rem_minmax(0,1fr)] items-stretch">
        <div className="relative select-none text-[0.625rem] tabular-nums text-zinc-600 dark:text-zinc-300" aria-hidden>
          {ticks.map(({ fraction, hz }) => (
            <span
              key={fraction}
              className="absolute right-1 -translate-y-1/2"
              style={{ top: `${Math.max(5, Math.min(95, 100 * (1 - fraction)))}%` }}
            >
              {frequencyText(hz)}
            </span>
          ))}
        </div>
        <button
          type="button"
          className={`relative ${eqEnabled ? "h-[clamp(4rem,calc(26dvh_-_10rem),8rem)] sm:h-[clamp(4.5rem,calc(26dvh_-_8.5rem),10rem)]" : "h-[clamp(10rem,50dvh,30rem)]"} cursor-crosshair overflow-hidden rounded-chip bg-[#0a0f1d] focus-visible:ring-2 focus-visible:ring-indigo-500`}
          aria-label={t("spectrum.seekPlot", { name })}
          onPointerMove={(e) => inspect(locate(e))}
          onKeyDown={(e) => {
            if (!e.key.startsWith("Arrow")) return;
            e.preventDefault();
            const dx = Number(e.key === "ArrowRight") - Number(e.key === "ArrowLeft");
            const dy = Number(e.key === "ArrowUp") - Number(e.key === "ArrowDown");
            inspect({
              column: Math.max(first, Math.min(first + count - 1, center.column + dx)),
              row: Math.max(0, Math.min(grid.height - 1, center.row + dy)),
            });
          }}
          onClick={(e) => {
            const point = e.detail === 0 ? center : locate(e);
            inspect(point);
            seek(start + ((point.column + 0.5) / grid.width) * (end - start));
          }}
          data-testid="spectrum-plot"
        >
          <canvas ref={canvas} width={count} height={grid.height} className="absolute inset-0 size-full" aria-hidden />
          {cursor && (
            <>
              <span
                className="pointer-events-none absolute inset-y-0 border-l border-dashed border-white/80"
                style={{ left: `${(100 * (cursor.column - first + 0.5)) / count}%` }}
              />
              <span
                className="pointer-events-none absolute inset-x-0 border-t border-dashed border-white/80"
                style={{ bottom: `${(100 * (cursor.row + 0.5)) / grid.height}%` }}
              />
            </>
          )}
          {ticks.slice(1, -1).map(({ fraction }) => (
            <span
              key={fraction}
              className="pointer-events-none absolute inset-x-0 border-t border-dashed border-white/25"
              style={{ top: `${100 * (1 - fraction)}%` }}
            />
          ))}
          <span
            aria-hidden
            className="pointer-events-none absolute inset-y-0 w-px bg-white shadow-[0_0_3px_#000]"
            style={{
              left: `calc((var(--spectrum-position, 0%) * ${grid.width} - ${100 * first}%) / ${count})`,
              opacity: "var(--spectrum-cursor, 0)",
            }}
          />
        </button>
      </div>
    </section>
  );
}

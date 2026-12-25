import { useEffect, useRef, useState } from "react";
import { fmtNumber, useT } from "../i18n";
import { usePlayer } from "./Player";

const width = 400;
const floor = -96;

export function EqSpectrum({ hz }: { hz: number }) {
  const { monitorEq, current, playing, sampleRate, eqSettings } = usePlayer();
  const t = useT();
  const [size, setSize] = useState(8192);
  const [speed, setSpeed] = useState(100);
  const [average, setAverage] = useState(250);
  const [smooth, setSmooth] = useState(0);
  const [freeze, setFreeze] = useState(false);
  const [hold, setHold] = useState(false);
  const [plots, setPlots] = useState<number[][]>([]);
  const [visible, setVisible] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let intersecting = false;
    const update = () => setVisible(intersecting && !document.hidden);
    document.addEventListener("visibilitychange", update);
    const observer = new IntersectionObserver(([entry]) => {
      intersecting = !!entry?.isIntersecting;
      update();
    });
    observer.observe(panel.current!);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", update);
    };
  }, []);
  useEffect(() => {
    setPlots([]);
    setFreeze(false);
  }, [current, sampleRate, eqSettings, size, smooth, hold, average]);
  useEffect(() => {
    if (!visible || !sampleRate || !playing || freeze) return;
    const tap = monitorEq(current?.channels ?? 2, size);
    if (!tap) return;
    const bins = new Float32Array(size / 2);
    // Web Audio §1.8.6 uses a Blackman window and a 1/N FFT. Convert
    // positive-frequency bins to peak amplitude for a bin-centred sinusoid.
    const normalization = (2 / 0.42) ** 2;
    const powers = new Float64Array(bins.length);
    const readyAt = performance.now() + (1000 * size) / sampleRate;
    const bounds = Array.from({ length: width + 1 }, (_, x) => {
      const center = (20 * 1000 ** (x / width) * size) / sampleRate;
      const span = smooth ? 2 ** (0.5 / smooth) : 1000 ** (0.5 / width);
      return [
        Math.max(1, Math.round(center / span)),
        Math.min(bins.length - 1, Math.max(1, Math.round(center * span))),
      ] as const;
    });
    const previous = [new Float64Array(width + 1), new Float64Array(width + 1)];
    let last = 0;
    const timer = window.setInterval(() => {
      const now = performance.now();
      if (now < readyAt) return;
      const decay = last && average ? Math.exp(-(now - last) / average) : 0;
      last = now;
      setPlots(
        previous.map((levels, side) => {
          tap.read(side, bins);
          for (let i = 1; i < bins.length; i++) powers[i] = normalization * 10 ** (bins[i]! / 10);
          return bounds.map(([lo, hi], x) => {
            let power = 0;
            for (let i = lo; i <= hi; i++) power = smooth ? power + powers[i]! : Math.max(power, powers[i]!);
            if (smooth) power /= Math.max(1, hi - lo + 1);
            levels[x] = hold ? Math.max(power, levels[x]!) : power * (1 - decay) + levels[x]! * decay;
            return 10 * Math.log10(levels[x]!);
          });
        }),
      );
    }, speed);
    return () => {
      clearInterval(timer);
      tap.disconnect();
    };
  }, [current, playing, sampleRate, monitorEq, size, speed, average, smooth, freeze, hold, visible, eqSettings]);
  const index = Math.round((Math.log10(hz / 20) * width) / 3);
  const reading = (side: number) => {
    const value = plots[side]?.[index];
    return value === undefined ? "—" : value < floor ? "< −96" : fmtNumber(value, 1);
  };
  const option = (
    label: string,
    value: number,
    set: (n: number) => void,
    list: number[],
    format: (n: number) => string,
  ) => (
    <label className="grid gap-1">
      {label}
      <select className="select" value={value} onChange={(e) => set(+e.target.value)}>
        {list.map((n) => (
          <option key={n} value={n}>
            {format(n)}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <div ref={panel} className="space-y-2" data-testid="eq-spectrum">
      <div className="flex flex-wrap gap-2 tabular-nums">
        <strong>{fmtNumber(hz)} Hz</strong>
        <span>
          ┄ {t("spectrumSignal.original")} {t("signal.dbfs", { n: reading(0) })}
        </span>
        <span>
          ━ {t("spectrumSignal.equalized")} {t("signal.dbfs", { n: reading(1) })}
        </span>
      </div>
      <div className="relative mx-4 rounded-panel bg-[#101422] py-2 text-white">
        <div className="pointer-events-none absolute inset-x-1 h-40">
          {[0, -24, -48, -72, -96].map((n) => (
            <span
              key={n}
              style={{ top: (100 * (8 - n)) / 108 + "%" }}
              className="absolute -translate-y-1/2 bg-[#101422]/80 text-[0.625rem]"
            >
              {n}
            </span>
          ))}
        </div>
        <svg viewBox="0 0 400 108" className="block h-40 w-full" preserveAspectRatio="none" aria-hidden>
          {[0, 24, 48, 72, 96].map((n) => (
            <path key={n} d={`M0 ${n + 8}h400`} stroke="#475569" />
          ))}
          {plots.map((line, i) => (
            <polyline
              key={i}
              points={line.map((y, x) => x + "," + (8 - Math.max(floor, Math.min(8, y)))).join(" ")}
              fill="none"
              stroke={i ? "#fbbf24" : "#bae6fd"}
              strokeWidth={1.6}
              strokeDasharray={i ? undefined : "5 3"}
              vectorEffect="non-scaling-stroke"
            />
          ))}
          <path d={`M${index} 0v108`} stroke="white" opacity=".65" />
        </svg>
        <div className="flex justify-between px-1">
          <span>{20} Hz</span>
          <span>{200} Hz</span>
          <span>{2} kHz</span>
          <span>{20} kHz</span>
        </div>
      </div>
      <p>{t("live.note")}</p>
      {!playing && <p>{t("live.wait")}</p>}
      <label className="inline-flex items-center gap-2">
        <input
          type="checkbox"
          checked={freeze}
          disabled={!plots.length}
          onChange={(e) => setFreeze(e.target.checked)}
        />
        {t("live.freeze")}
      </label>
      <details>
        <summary className="cursor-pointer">{t("live.options")}</summary>
        <div className="mt-2 flex flex-wrap items-end gap-3">
          {option(t("live.fft"), size, setSize, [2048, 8192, 16384], String)}
          {option(t("live.speed"), speed, setSpeed, [50, 100, 250], (n) => n + " ms")}
          {option(t("live.average"), average, setAverage, [0, 250, 1000, 3000], (n) => n + " ms")}
          {option(t("live.smooth"), smooth, setSmooth, [0, 12, 6, 3], (n) => (n ? "1/" + n : t("player.modeOff")))}
          <label>
            <input type="checkbox" checked={hold} onChange={(e) => setHold(e.target.checked)} /> {t("live.hold")}
          </label>
        </div>
      </details>
    </div>
  );
}

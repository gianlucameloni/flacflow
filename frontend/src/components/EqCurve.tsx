import { useId, useMemo, useState } from "react";
import { responseCurve } from "../audio/eqResponse";
import { EQ_LIMITS, limitEq, type EqBand, type EqSettings } from "../audio/equalizer";
import { fmtNumber, useT } from "../i18n";
import { Alert } from "./ui/Alert";

const frequency = (x: number) => 20 * 1000 ** x;
const position = (hz: number) => Math.log10(hz / 20) / 3;
const samples = Array.from({ length: 401 }, (_, n) => frequency(n / 400));

function plot(settings: EqSettings, rate: number) {
  // Include narrow peaks between grid samples and the ends of the spectrum for shelves.
  const centers = settings.bands.map(b => Math.min(b.frequency, rate * 0.499));
  const hz = [0, ...samples.filter(f => f < rate / 2), ...centers, rate / 2].sort((a, b) => a - b);
  const db = responseCurve({ ...settings, name: "" }, rate, hz, false);
  const peak = Math.max(...db);
  const range = Math.max(20, Math.ceil(Math.max(peak, -Math.min(...db)) / 10) * 10);
  const points = hz.flatMap((f, i) => f < 20 || f > 20000 ? [] : [position(f) * 400 + "," + -db[i]!]).join(" ");
  // Round down to the next half dB. Ignore floating point noise around unity.
  const suggested = peak > 0.001 ? Math.floor((settings.preampDb - peak + 1e-6) * 2) / 2 : null;
  return { points, range, suggested };
}

export function EqCurve({ settings, rate, change, selected: index, onSelect: handleSelect, compact }: {
  settings: EqSettings;
  rate?: number | null;
  change: (index: number, patch: Partial<EqBand>) => void;
  selected?: number;
  onSelect?: (index: number) => void;
  compact?: boolean;
}) {
  const t = useT();
  const hint = useId();
  const [active, setActive] = useState(0);
  const selected = index ?? active;
  const onSelect = handleSelect ?? setActive;
  const band = settings.bands[selected];
  const { points, range, suggested } = useMemo(() => plot(settings, rate || 48000), [settings, rate]);
  // Keep the gain axis still under the pointer even if the response goes off scale.
  const [dragRange, setDragRange] = useState<number | null>(null);
  const scale = dragRange ?? range;
  const label = (b: EqBand, i: number) => t("player.eqBand", { n: i + 1 }) + " · "
    + t("player.bandValue", { hz: b.frequency, gain: b.gain });

  return <figure className="space-y-2 text-xs">
    <div className="flex flex-wrap justify-between gap-x-2 tabular-nums">
      <span>±{scale} dB</span>
      {band && <strong>{label(band, selected)}{band.type === "peaking" && <> · Q {band.q}</>}</strong>}
    </div>
    <div className={`relative mx-4 rounded-panel bg-(--surface-raised) ${compact ? "h-36" : "h-52"}`}>
      <svg viewBox={`0 -${scale} 400 ${2 * scale}`} preserveAspectRatio="none" className="absolute size-full" aria-hidden="true">
        <path d={`M0 -${scale / 2}H400M0 ${scale / 2}H400M133 -${scale}V${scale}M267 -${scale}V${scale}`}
          fill="none" stroke="currentColor" opacity=".17" vectorEffect="non-scaling-stroke" />
        <path d="M0 0H400" stroke="currentColor" opacity=".5" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />
        <polyline points={points} fill="none" stroke="var(--plot-current)" vectorEffect="non-scaling-stroke" strokeWidth="2" />
      </svg>
      {settings.bands.map((b, i) => (
        <button key={i} type="button" aria-label={label(b, i)} aria-pressed={i === selected} aria-describedby={hint}
          style={{ left: position(b.frequency) * 100 + "%", top: (50 - b.gain * 50 / scale) + "%" }}
          className="absolute grid size-7 -translate-1/2 cursor-grab touch-none select-none place-items-center rounded-full border-2 border-(--plot-current) bg-(--surface) font-semibold shadow aria-pressed:z-10 aria-pressed:border-(--surface) aria-pressed:bg-(--accent) aria-pressed:text-(--on-accent) aria-pressed:ring-2 aria-pressed:ring-(--plot-current) active:cursor-grabbing"
          onFocus={() => onSelect(i)} onClick={() => onSelect(i)}
          onPointerDown={e => {
            if (!e.isPrimary || e.button !== 0) return;
            onSelect(i);
            setDragRange(range);
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onLostPointerCapture={() => setDragRange(null)}
          onPointerMove={e => {
            if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
            const r = e.currentTarget.parentElement!.getBoundingClientRect();
            const x = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
            const db = scale * (1 - 2 * (e.clientY - r.top) / r.height);
            change(i, {
              frequency: Math.round(frequency(x)),
              gain: limitEq(Math.round(db * 2) / 2, EQ_LIMITS.gain, b.gain),
            });
          }}
          onKeyDown={e => {
            const dx = Number(e.key === "ArrowRight") - Number(e.key === "ArrowLeft");
            const dy = Number(e.key === "ArrowUp") - Number(e.key === "ArrowDown");
            if (!dx && !dy) return;
            e.preventDefault();
            e.stopPropagation();
            change(i, dx
              ? { frequency: limitEq(Math.round(b.frequency * 2 ** (dx / 12)), EQ_LIMITS.frequency, b.frequency) }
              : { gain: limitEq(b.gain + dy / 2, EQ_LIMITS.gain, b.gain) });
          }}>{i + 1}</button>
      ))}
    </div>
    <div className="flex justify-between"><span>{20} Hz</span><span>{200} Hz</span><span>{2} kHz</span><span>{20} kHz</span></div>
    <figcaption id={hint} className="text-zinc-600 dark:text-zinc-300">{band ? t("player.curve") : t("player.flatCurve")}</figcaption>
    {suggested !== null && <Alert tone="warn">
      {suggested < EQ_LIMITS.preampDb.min ? t("player.eqHeadroom") : t("player.suggestPreamp", { db: fmtNumber(suggested, 1) })}
    </Alert>}
  </figure>;
}

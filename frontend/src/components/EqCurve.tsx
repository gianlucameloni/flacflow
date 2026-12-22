import { useMemo, useState } from "react";
import { responseCurve } from "../audio/eqResponse";
import { EQ_LIMITS, limitEq, type EqBand, type EqSettings } from "../audio/equalizer";
import { useT } from "../i18n";

const frequency = (x: number) => 20 * 1000 ** x;
const position = (hz: number) => Math.log10(hz / 20) / 3;
const samples = Array.from({ length: 401 }, (_, n) => frequency(n / 400));
const y = (gain: number) => 50 - gain * 2.5;

export function EqCurve({ settings, rate, change }: {
  settings: EqSettings;
  rate?: number | null;
  change: (index: number, patch: Partial<EqBand>) => void;
}) {
  const t = useT();
  const [selected, select] = useState(0);
  const band = settings.bands[selected];
  const points = useMemo(() => responseCurve({ ...settings, name: "" }, rate || 48000,
    samples.filter(hz => hz < (rate || 48000) / 2), false)
    .map((db, i) => i + "," + y(db)).join(" "), [settings, rate]);
  return <figure className="space-y-2 text-xs">
    <div className="flex justify-between gap-2">
      <span>±{20} dB</span>
      {band && <strong className="tabular-nums">{t("player.eqBand", { n: selected + 1 })} · {t("player.bandValue", { hz: band.frequency, gain: band.gain })}</strong>}
    </div>
    <div className="relative mx-3 h-36 rounded-panel bg-zinc-500/10">
      <svg viewBox="0 0 400 100" preserveAspectRatio="none" className="absolute size-full" aria-hidden="true">
        <path d="M0 25H400M0 50H400M0 75H400M133 0V100M267 0V100" fill="none" stroke="currentColor" opacity=".17" />
        <polyline points={points} fill="none" stroke="var(--accent)" vectorEffect="non-scaling-stroke" strokeWidth="2" />
      </svg>
      {settings.bands.map((b, i) => {
        const label = t("player.eqBand", { n: i + 1 });
        const update = (hz: number, db: number) => change(i, {
          frequency: limitEq(Math.round(hz), EQ_LIMITS.frequency, b.frequency),
          gain: limitEq(Math.round(db * 2) / 2, EQ_LIMITS.gain, b.gain),
        });
        return <button key={i} type="button" aria-label={label + " · " + t("player.bandValue", { hz: b.frequency, gain: b.gain })}
          style={{ left: position(b.frequency) * 100 + "%", top: y(b.gain) + "%" }}
          className="absolute grid size-5 -translate-1/2 cursor-grab touch-none place-items-center rounded-full bg-(--accent) text-(--on-accent) shadow"
          onFocus={() => select(i)}
          onPointerDown={e => { select(i); e.currentTarget.setPointerCapture(e.pointerId); }}
          onPointerMove={e => {
            if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
            const r = e.currentTarget.parentElement!.getBoundingClientRect();
            update(frequency((e.clientX - r.left) / r.width), 20 - 40 * (e.clientY - r.top) / r.height);
          }}
          onKeyDown={e => {
            const dx = Number(e.key === "ArrowRight") - Number(e.key === "ArrowLeft");
            const dy = Number(e.key === "ArrowUp") - Number(e.key === "ArrowDown");
            if (dx || dy) {
              e.preventDefault();
              update(b.frequency * 2 ** (dx / 12), b.gain + dy / 2);
            }
          }}>{i + 1}</button>;
      })}
    </div>
    <div className="flex justify-between"><span>{20} Hz</span><span>{200} Hz</span><span>{2} kHz</span><span>{20} kHz</span></div>
    <figcaption className="opacity-75">{t("player.curve")}</figcaption>
  </figure>;
}

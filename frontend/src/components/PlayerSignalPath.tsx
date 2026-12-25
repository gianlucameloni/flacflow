import { type ReactNode, useEffect, useMemo, useState } from "react";
import { responseCurve } from "../audio/eqResponse";
import { effectiveListenMode } from "../audio/equalizer";
import type { PlayItem } from "../audio/playQueue";
import { useT } from "../i18n";
import { fmtNumber } from "../i18n/format";
import { Button } from "./ui/Button";
import { usePlayer } from "./Player";

const gainDb = (level: number) => 20 * Math.log10(level);
const signed = (db: number) => `${db > 0 ? "+" : ""}${fmtNumber(db, 1)}`;
const hz = (rate: number) => `${fmtNumber(rate / 1000, rate % 100 ? 3 : rate % 1000 ? 1 : 0)} kHz`;

function SignalRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="relative grid grid-cols-1 gap-1 border-l-2 border-zinc-300 pl-4 before:absolute before:top-2 before:-left-[5px] before:size-2 before:rounded-full before:bg-(--accent) sm:grid-cols-2 dark:border-zinc-600">
      <dt className="text-zinc-600 dark:text-zinc-400">{label}</dt>
      <dd className="min-w-0 break-words font-medium tabular-nums">{children}</dd>
    </div>
  );
}

export function PlayerSignalPath({ item }: { item: PlayItem }) {
  const t = useT();
  const p = usePlayer();
  const { playing, eqSettings, volume, sampleRate, monitorOutput, appliedReplayGain, replayGainPeak } = p;
  const [sampledPeak, setSampledPeak] = useState<number | null>(null);
  const mode = effectiveListenMode(eqSettings.enabled && !!sampleRate, p.listenMode);
  const sourcePeak = item.sourcePeakDb ?? replayGainPeak;
  const { level, kind } = appliedReplayGain;
  const audibleGain = !sampleRate && volume > 0 ? Math.min(level, 1 / volume) : level;
  const peakDb = sampledPeak === null ? null : gainDb(sampledPeak);
  const estimatedDb = useMemo(() => {
    // Applying the largest steady-state filter gain to a source peak gives a
    // screening estimate. It is not a bound for transient or intersample peaks.
    if (sourcePeak === undefined || !sampleRate || mode === "difference") return null;
    if (volume === 0) return -Infinity;
    const boost =
      mode === "original"
        ? 0
        : Math.max(
            ...responseCurve(
              { ...eqSettings, name: "" },
              sampleRate,
              [0, ...Array.from({ length: 768 }, (_, i) => (sampleRate / 2) * 2 ** ((i - 767) / 64))],
              false,
            ),
          );
    return sourcePeak + gainDb(volume * level) + boost;
  }, [sourcePeak, sampleRate, eqSettings, mode, volume, level]);

  useEffect(() => {
    setSampledPeak(null);
  }, [eqSettings, item, level, mode, sampleRate, volume]);
  useEffect(() => {
    if (!sampleRate || !playing) return;
    const tap = monitorOutput(item.channels ?? 0);
    if (!tap) return;
    let frame = 0;
    let last = performance.now() + (16_384 / sampleRate) * 1000;
    const read = (time: number) => {
      if (time - last >= 50) {
        last = time;
        const next = tap.peak();
        if (next > 0) setSampledPeak((peak) => Math.max(peak ?? 0, next));
      }
      frame = requestAnimationFrame(read);
    };
    frame = requestAnimationFrame(read);
    return () => {
      cancelAnimationFrame(frame);
      tap.disconnect();
    };
  }, [monitorOutput, item, sampleRate, playing, eqSettings, level, mode, volume]);

  const unknown = t("signal.unknown");
  const describe = (format?: string, rate?: number, depth?: number) =>
    [format || unknown, rate ? hz(rate) : undefined, depth ? t("signal.bits", { n: depth }) : undefined]
      .filter(Boolean)
      .join(" · ");
  const dbFullScale = (db: number) => t("signal.dbfs", { n: Number.isFinite(db) ? signed(db) : "−∞" });

  return (
    <section
      className="space-y-2 rounded-control border border-zinc-200 p-3 dark:border-zinc-700"
      aria-label={t("signal.title")}
    >
      <dl className="grid gap-y-2 text-sm">
        <SignalRow label={t(item.libraryId ? "signal.librarySource" : "signal.workspaceSource")}>
          {item.preview
            ? describe(item.preview.sourceFormat, item.preview.sourceSampleRate, item.preview.sourceBitDepth)
            : describe(item.format, item.sampleRate, item.bitDepth)}
        </SignalRow>
        {item.preview && (
          <>
            <SignalRow label={t("signal.encoder")}>{item.preview.encoder || t("signal.passthrough")}</SignalRow>
            <SignalRow label={t("signal.transport")}>{describe(item.format, item.sampleRate)}</SignalRow>
          </>
        )}
        <SignalRow label={t("signal.engine")}>
          {sampleRate ? t("signal.webAudio", { rate: hz(sampleRate) }) : t("signal.native")}
          {sampleRate && item.sampleRate && item.sampleRate !== sampleRate ? (
            <small className="block">{t("signal.resampled")}</small>
          ) : null}
        </SignalRow>
        <SignalRow label={t("player.replayGain")}>
          {p.replayGain === "off" || item.preview
            ? t("player.modeOff")
            : kind
              ? `${t(kind === "album" ? "player.replayGainAlbum" : "player.replayGainTrack")} · ${signed(gainDb(audibleGain))} dB`
              : t("signal.noGain")}
        </SignalRow>
        <SignalRow label={t("player.eqTitle")}>
          {mode === "original"
            ? t("signal.bypass")
            : t(mode === "difference" ? "spectrumSignal.difference" : "spectrumSignal.equalized")}
        </SignalRow>
        <SignalRow label={t("signal.preamp")}>
          {mode === "original" ? t("signal.bypass") : `${signed(eqSettings.preampDb)} dB`}
        </SignalRow>
        <SignalRow label={t("signal.volume")}>
          {fmtNumber(100 * volume)}% · {volume ? signed(gainDb(volume)) : "−∞"} dB
        </SignalRow>
        <SignalRow label={t("signal.measured")}>
          {peakDb === null ? (
            t("signal.noPeak")
          ) : (
            <span className={peakDb >= 0 ? "text-amber-700 dark:text-amber-300" : undefined}>
              {dbFullScale(peakDb)}
              {peakDb >= 0 && ` · ${t("signal.fullScale")}`}
            </span>
          )}
        </SignalRow>
        {peakDb !== null && (
          <SignalRow label={t("signal.margin")}>
            <div className="flex flex-wrap items-center gap-2">
              <meter min={-60} max={0} value={Math.max(-60, Math.min(0, peakDb))} aria-label={t("signal.measured")} />
              {fmtNumber(Math.max(0, -peakDb), 1)} dB
              <Button size="sm" onClick={() => setSampledPeak(null)}>
                {t("signal.reset")}
              </Button>
            </div>
          </SignalRow>
        )}
        <SignalRow label={t("signal.estimated")}>
          {estimatedDb === null ? (
            unknown
          ) : (
            <span className={estimatedDb >= 0 ? "text-amber-700 dark:text-amber-300" : undefined}>
              {dbFullScale(estimatedDb)}
              {estimatedDb >= 0 && ` · ${t("signal.risk")}`}
            </span>
          )}
        </SignalRow>
        <SignalRow label={t("signal.hardware")}>{unknown}</SignalRow>
      </dl>
      <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("signal.peakHelp")}</p>
    </section>
  );
}

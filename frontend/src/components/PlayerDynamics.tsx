import { useEffect, useMemo, useState } from "react";
import { renderEqualizer, type EqSettings } from "../audio/equalizer";
import { audioWork, type SpectrumSource } from "../audio/spectrumSource";
import type { DynamicsData } from "../audio/listeningDynamics";
import { fmtNumber, useT } from "../i18n";
import { formatDuration } from "../lib";
import { Button } from "./ui/Button";

type Props = {
  wet: boolean;
  setWet: (value: boolean) => void;
  source: SpectrumSource;
  settings: EqSettings;
  time: number;
  seek: (at: number) => void;
};

export function PlayerDynamics({ wet, setWet, source, settings, time, seek }: Props) {
  const t = useT();

  const [retry, setRetry] = useState(0);
  const [data, setData] = useState<DynamicsData | null>(null);
  const [failed, setFailed] = useState(false);
  const supported = source.audio.numberOfChannels <= 2;
  useEffect(() => {
    setData(null);
    setFailed(false);
    if (!supported) return;
    const ctl = new AbortController();
    let worker: Worker | undefined;
    const fail = () => {
      worker?.terminate();
      if (!ctl.signal.aborted) setFailed(true);
    };
    async function load() {
      const audio =
        wet && settings.enabled
          ? await audioWork(ctl.signal, () => renderEqualizer(source.audio, settings))
          : source.audio;
      ctl.signal.throwIfAborted();
      worker = new Worker(new URL("../audio/listeningDynamics.worker.ts", import.meta.url), { type: "module" });
      worker.onmessage = (event: MessageEvent<DynamicsData>) => {
        if (!ctl.signal.aborted) setData(event.data);
        worker?.terminate();
      };
      worker.onerror = fail;
      const channels = Array.from({ length: audio.numberOfChannels }, (_, c) => audio.getChannelData(c).slice());
      worker.postMessage(
        { channels, first: source.firstFrame, rate: audio.sampleRate },
        channels.map((channel) => channel.buffer),
      );
    }
    void load().catch(fail);
    return () => {
      ctl.abort();
      worker?.terminate();
    };
  }, [source, settings, supported, wet, retry]);
  if (!supported) return <p>{t("dynamics.unsupported")}</p>;
  return (
    <section className="space-y-3 text-sm" aria-label={t("dynamics.title")}>
      <label className="flex flex-wrap items-center gap-2">
        {t("dynamics.signal")}
        <select
          className="select w-auto"
          value={settings.enabled && wet ? "wet" : "dry"}
          onChange={(e) => setWet(e.target.value === "wet")}
        >
          <option value="dry">{t("spectrumSignal.original")}</option>
          <option value="wet" disabled={!settings.enabled}>
            {t("spectrumSignal.equalized")}
          </option>
        </select>
      </label>
      <p className="text-xs">{t("dynamics.note")}</p>
      {failed ? (
        <p role="alert">
          {t("dynamics.error")} <Button onClick={() => setRetry(retry + 1)}>{t("common.retry")}</Button>
        </p>
      ) : data ? (
        <Timeline data={data} start={source.start} time={time} seek={seek} />
      ) : (
        <p role="status">{t("spectrum.calculating")}</p>
      )}
    </section>
  );
}

function Timeline({
  data,
  start,
  time,
  seek,
}: {
  data: DynamicsData;
  start: number;
  time: number;
  seek: Props["seek"];
}) {
  const t = useT();
  const length = data.peaks[0]!.length;
  const index = Math.max(0, Math.min(length - 1, Math.floor((time - start) * 10)));
  const paths = useMemo(
    () =>
      [data.momentary, data.shortTerm].map((series) =>
        series
          .map((v, i) =>
            v === null ? "" : (series[i - 1] == null ? "M" : "L") + i + " " + Math.min(70, Math.max(0, -v)),
          )
          .join(" "),
      ),
    [data],
  );
  const value = (n: number | null | undefined, unit = "LUFS") => (n == null ? "—" : fmtNumber(n, 1) + " " + unit);
  const maximum = Math.max(1, ...data.histogram);
  return (
    <div className="space-y-3" data-testid="dynamics-chart">
      <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {[
          ["━ " + t("dynamics.moment"), value(data.momentary[index])],
          ["┄ " + t("dynamics.short"), value(data.shortTerm[index])],
          [t("dynamics.integrated"), value(data.integrated)],
          [t("dynamics.peak"), value(data.truePeak, "dBTP")],
          ...data.peaks.map((p, i) => [t("dynamics.sample", { n: i + 1 }), value(p[index], "dBFS")]),
        ].map(([label, n]) => (
          <div key={label} className="rounded-panel bg-(--surface-raised) p-2">
            <dt className="text-xs">{label}</dt>
            <dd className="font-semibold tabular-nums">{n}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs">{t("dynamics.missing")}</p>
      <div className="flex gap-2 rounded-panel bg-[#101422] px-2 py-4 text-xs text-white">
        <div className="relative h-40 w-6">
          {[0, -14, -28, -42, -56, -70].map((n) => (
            <span className="absolute -translate-y-1/2" style={{ top: (-100 * n) / 70 + "%" }} key={n}>
              {n}
            </span>
          ))}
        </div>
        <div className="min-w-0 flex-1">
          <svg
            className="block h-40 w-full cursor-pointer"
            viewBox={`0 0 ${length} 70`}
            preserveAspectRatio="none"
            aria-hidden
            onClick={(e) => {
              const box = e.currentTarget.getBoundingClientRect();
              seek(start + Math.min(length - 1, Math.floor((length * (e.clientX - box.left)) / box.width)) / 10);
            }}
          >
            {[14, 28, 42, 56].map((n) => (
              <path key={n} d={`M0 ${n}h${length}`} stroke="#475569" vectorEffect="non-scaling-stroke" />
            ))}
            {paths.map((d, i) => (
              <path
                key={i}
                d={d}
                stroke={i ? "#fbbf24" : "#bae6fd"}
                strokeWidth="2"
                fill="none"
                strokeDasharray={i ? "5 3" : undefined}
                vectorEffect="non-scaling-stroke"
              />
            ))}
            <path d={`M${index} 0v70`} stroke="white" vectorEffect="non-scaling-stroke" />
          </svg>
        </div>
      </div>
      <input
        type="range"
        min="0"
        max={length - 1}
        value={index}
        aria-label={t("dynamics.cursor")}
        aria-valuetext={fmtNumber(start + index / 10, 1) + " s"}
        className="w-full"
        onChange={(e) => seek(start + Number(e.target.value) / 10)}
      />
      <div className="flex justify-between text-xs">
        <span>{formatDuration(start)}</span>
        <span>{formatDuration(start + length / 10)}</span>
      </div>
      <details>
        <summary className="cursor-pointer font-semibold">{t("dynamics.hist")}</summary>
        <p className="my-2 text-xs">{t("dynamics.bins")}</p>
        {data.histogram.map((count, i) => (
          <div key={i} className="grid grid-cols-[7rem_1fr_3rem] items-center gap-2 text-xs tabular-nums">
            <span>{i === 0 ? "< −42" : i === 15 ? "≥ 0" : (i - 15) * 3 + " … " + (i - 14) * 3}</span>
            <span className="h-2 rounded-chip bg-(--accent)" style={{ width: (100 * count) / maximum + "%" }} />
            <span>{count}</span>
          </div>
        ))}
      </details>
    </div>
  );
}

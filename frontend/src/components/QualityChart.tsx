import { Fragment, useMemo } from "react";
import type { TrackView } from "../api/types";
import { lookup } from "../grid/tags";
import { useT, fmtNumber, formatKhz } from "../i18n";
import { ANALYSIS_STATUS_LABEL, formatDuration } from "../lib";
import { chartData, chartScale, metrics, type Metric } from "./qualityChartModel";

interface Props {
  tracks: TrackView[];
  multiDisc: boolean;
  metric: Metric | null;
  choose: (metric: Metric) => void;
  inspect: (id: number) => void;
}

export function QualityChart({ tracks, multiDisc, metric, choose, inspect }: Props) {
  const t = useT();
  const { rows, first } = useMemo(() => chartData(tracks), [tracks]);
  const key = metric ?? first;
  const { min, max, position, measured } = chartScale(rows, key);
  const rate = new Intl.NumberFormat(t.lang, { maximumFractionDigits: 3 });
  const zero = position(0);
  function format(value: number) {
    if (key === "truePeak") return t("analysisLevels.tpShort", { tp: (value > 0 ? "+" : "") + fmtNumber(value, 1) });
    return key === "cutoff" ? formatKhz(value) : fmtNumber(value);
  }
  function reason(track: TrackView) {
    if (track.integrity.stale) return t("qualityReport.stale");
    if (track.lossy) return t("qualityReport.notApplicable");
    return track.analysis.status === "done"
      ? t("qualityReport.notMeasured")
      : ANALYSIS_STATUS_LABEL[track.analysis.status];
  }
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <label className="flex max-w-full flex-wrap items-center gap-2 font-medium">
          {t("qualityReport.measure")}
          <select
            className="select w-auto max-w-full"
            value={key}
            onChange={(event) => choose(event.target.value as Metric)}
          >
            {metrics.map((m) => (
              <option value={m} key={m}>
                {t(`qualityReport.${m}`)}
              </option>
            ))}
          </select>
        </label>
        <p className="text-xs text-zinc-600 dark:text-zinc-300">
          {t("qualityReport.graphHelp")} {measured > 0 && key === "cutoff" && t("qualityReport.limitMarker")}
          {measured > 0 && key === "truePeak" && t("qualityReport.zeroMarker")}
        </p>
      </div>
      {!measured && <p role="status">{t("qualityReport.noMeasure")}</p>}
      <div className="divide-y divide-zinc-200 dark:divide-zinc-700">
        {rows.map((row, i) => {
          const { track, nyquist } = row;
          const value = row[key];
          const point = value === null ? 0 : position(value);
          const title = lookup(track.tags, "TITLE")?.[0]?.trim() || track.filename;
          const number = lookup(track.tags, "TRACKNUMBER")?.[0]?.trim();
          const newDisc = i === 0 || track.disc !== rows[i - 1]?.track.disc;
          return (
            <Fragment key={track.id}>
              {newDisc && (
                <div className="grid gap-1 px-2 py-2 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)_9rem] sm:gap-4">
                  <h4 className="font-semibold">
                    {multiDisc
                      ? track.disc === null
                        ? t("qualityReport.unknownDisc")
                        : t("qualityReport.disc", { n: track.disc })
                      : t(`qualityReport.${key}`)}
                  </h4>
                  {measured > 0 && (
                    <span className="flex justify-between text-xs tabular-nums" aria-hidden>
                      <span>{format(min)}</span>
                      <span>{format(max)}</span>
                    </span>
                  )}
                </div>
              )}
              <button
                type="button"
                className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 rounded-chip px-2 py-3 text-left hover:bg-zinc-100 dark:hover:bg-zinc-800 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)_9rem] sm:gap-4"
                data-quality-chart={track.id}
                onClick={() => inspect(track.id)}
              >
                <span className="min-w-0 wrap-anywhere">
                  {number && <span className="mr-2 tabular-nums">{number}</span>}
                  <strong className="font-medium">{title}</strong>
                  {title !== track.filename && (
                    <small className="block text-zinc-600 dark:text-zinc-300">{track.filename}</small>
                  )}
                </span>
                <span
                  className="relative col-span-2 row-start-2 h-2 rounded-full bg-zinc-200 dark:bg-zinc-700 sm:col-span-1 sm:col-start-2 sm:row-start-1"
                  aria-hidden
                  hidden={value === null}
                >
                  {value !== null && (
                    <>
                      <span
                        className="absolute inset-y-0 rounded-full bg-(--accent)"
                        style={{ left: `${Math.min(zero, point)}%`, width: `${Math.abs(point - zero)}%` }}
                      />
                      {key === "truePeak" && (
                        <span className="absolute -inset-y-1 border-l-2 border-current" style={{ left: `${zero}%` }} />
                      )}
                      {key === "cutoff" && nyquist !== null && (
                        <span
                          className="absolute -inset-y-1 border-l-2 border-current"
                          style={{ left: `${position(nyquist)}%` }}
                        />
                      )}
                      <span
                        className="absolute top-1/2 size-3 -translate-1/2 rounded-full border-2 border-current bg-(--surface-raised)"
                        style={{ left: `${point}%` }}
                      />
                    </>
                  )}
                </span>
                <span className="col-start-2 row-start-1 max-w-36 wrap-anywhere text-right tabular-nums sm:col-start-3">
                  {value === null ? (
                    <span className="text-xs">— {reason(track)}</span>
                  ) : (
                    <strong>{format(value)}</strong>
                  )}
                  {key === "cutoff" && nyquist !== null && value !== null && (
                    <small className="block">
                      {t("qualityReport.nyquist", { value: rate.format(nyquist / 1000) + " kHz" })}
                    </small>
                  )}
                  {key === "clipping" && <small className="block">{formatDuration(track.duration)}</small>}
                </span>
              </button>
            </Fragment>
          );
        })}
      </div>
    </div>
  );
}

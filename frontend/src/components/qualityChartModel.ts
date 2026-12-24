import type { TrackView } from "../api/types";

export const metrics = ["dr", "truePeak", "cutoff", "clipping"] as const;
export type Metric = (typeof metrics)[number];

function measurement(track: TrackView) {
  const data = !track.lossy && !track.integrity.stale && track.analysis.status === "done" ? track.analysis.data : null;
  const rate = data?.sample_rate || track.sample_rate;
  return {
    track,
    dr: data?.levels?.dr ?? null,
    truePeak: data?.levels?.true_peak_db ?? null,
    cutoff: data?.cutoff_hz ?? null,
    clipping: data?.levels?.clipped_runs ?? null,
    nyquist: data && rate > 0 ? rate / 2 : null,
  };
}

export function chartData(tracks: TrackView[]) {
  const rows = tracks.map(measurement);
  const first = metrics.find((key) => rows.some((row) => row[key] !== null)) ?? "dr";
  return { rows, first };
}

export function chartScale(rows: ReturnType<typeof chartData>["rows"], metric: Metric) {
  let min = 0;
  let max = 0;
  let measured = 0;
  for (const row of rows) {
    const value = row[metric];
    if (value === null) continue;
    measured++;
    if (metric === "truePeak") min = Math.min(min, value);
    max = Math.max(max, value, metric === "cutoff" ? (row.nyquist ?? 0) : 0);
  }
  if (min === max) max = metric === "cutoff" ? 1000 : 1;
  const position = (value: number) => (100 * (value - min)) / (max - min);
  return { min, max, measured, position };
}

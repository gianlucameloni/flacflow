import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, apiHeaders } from "../api/client";
import type { TrackRow } from "../api/types";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { CONFIDENCE_LABEL, heuristicNote, VERDICT_LABEL, VERDICT_TONE, formatDuration, formatKhz } from "../lib";
import { VerdictIcon } from "./StatusIcons";
import { SpectrumDetails } from "./SpectrumDetails";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { usePlayer, usePlayerClock } from "./Player";
import { fmtNumber, useT } from "../i18n";

const GUIDES = [16000, 19500, 20000, 22050, 24000];
const W = 1000;
const H = 500;

interface Loaded {
  url: string;
  box: [number, number, number, number];
  nyquist: number;
  fftSize: number;
  floor: number;
}

/** The spectrogram of one track (ffmpeg PNG) with a frequency guide and the analysis verdict. */
export function SpectrogramDialog({ track, onClose, onPlay }: { track: TrackRow | null; onClose: () => void; onPlay?: (trackId: number, at?: number) => void }) {
  const t = useT();
  const player = usePlayer();
  const { time } = usePlayerClock();
  const cursor = useRef<SVGLineElement | null>(null);
  const isCurrent = track !== null && player.current?.id === track.id && !player.current.audioUrl;
  const dur = track?.duration || 0;
  const [img, setImg] = useState<Loaded | null>(null);
  const [size, setSize] = useState<[number, number] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false); // 503: no free process slot, retry offered
  const [attempt, setAttempt] = useState(0);
  const run = useAnalysisRun();
  const id = track?.id;

  useEffect(() => {
    setImg(null);
    setSize(null);
    setError(null);
    setBusy(false);
    if (id === undefined) return;
    const ctl = new AbortController();
    let url: string | null = null;
    fetch(api.spectrogramUrl(id, W, H), { signal: ctl.signal, headers: apiHeaders() })
      .then(async (r) => {
        if (!r.ok) {
          if (r.status === 503) setBusy(true);
          const body = await r.json().catch(() => null);
          throw new Error(body?.detail ?? t("common.errorStatus", { status: r.status }));
        }
        const box = (r.headers.get("X-Plot-Box") ?? "").split(",").map(Number) as [number, number, number, number];
        const nyquist = Number(r.headers.get("X-Nyquist"));
        const fftSize = Number(r.headers.get("X-FFT-Size"));
        const floor = Number(r.headers.get("X-Spectrum-Floor"));
        const png = await r.blob();
        if (ctl.signal.aborted) return;
        url = URL.createObjectURL(png);
        setImg({ url, box, nyquist, fftSize, floor });
      })
      .catch((e) => {
        if (!ctl.signal.aborted) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      ctl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, attempt]);

  // playback cursor: follows the audio clock frame by frame while playing
  useEffect(() => {
    const line = cursor.current;
    if (!line || !img || !size || !isCurrent || dur <= 0) return;
    const [x0, , w] = img.box;
    let raf = 0;
    const draw = () => {
      const x = x0 + w * Math.min(1, player.now() / dur);
      line.setAttribute("x1", String(x));
      line.setAttribute("x2", String(x));
      if (player.playing) raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [img, size, isCurrent, dur, player.playing, player.now, player.playing ? 0 : time]);

  const seekTo = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!track || !onPlay || !img || !size || dur <= 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * size[0];
    const [x0, , w] = img.box;
    if (x < x0 || x > x0 + w) return;
    onPlay(track.id, ((x - x0) / w) * dur);
  };

  const a = track?.analysis;
  const d = a?.data ?? null;
  const [bx, by, bw, bh] = img?.box ?? [0, 0, 0, 0];
  const yOf = (hz: number) => by + bh * (1 - hz / (img?.nyquist ?? 1));

  return (
    <Dialog
      open={track !== null}
      onClose={onClose}
      size="full"
      testId="spectrogram-dialog"
      title={<span className="block truncate">{t("common.spectrogramTitle", { name: track?.filename ?? "" })}</span>}
      subtitle={
        track && (
          <span data-testid="spectro-info">
            {t("common.spectroInfo", {
              rate: (track.sample_rate / 1000).toFixed(track.sample_rate % 1000 ? 1 : 0),
              depth: track.bit_depth,
              channels: track.channels === 2 ? t("common.stereo") : `${track.channels} ch`,
              duration: formatDuration(track.duration),
              nyquist: formatKhz(track.sample_rate / 2),
            })}
          </span>
        )
      }
      footer={<Button onClick={onClose}>{t("common.close")}</Button>}
    >
      {track && (
        <>
          <div className="overflow-auto rounded-chip border border-zinc-200 bg-black dark:border-zinc-700" style={{ maxHeight: "60vh" }}>
            {error && (
              <p className="p-4 text-sm text-red-400">
                {error}
                {busy && (
                  <Button className="ml-3" data-testid="spectrogram-retry" onClick={() => setAttempt((n) => n + 1)}>
                    {t("common.retry")}
                  </Button>
                )}
              </p>
            )}
            {!img && !error && <p className="p-4 text-sm text-zinc-300">{t("common.generatingTheSpectrogram")}</p>}
            {img && (
              <div className={`relative inline-block min-w-full ${onPlay ? "cursor-crosshair" : ""}`} data-testid="spectro-image" onClick={seekTo}>
                <img
                  src={img.url}
                  alt={t("common.spectrogramOf", { name: track.filename })}
                  className="block h-auto w-full"
                  onLoad={(e) => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])}
                />
                {size && (
                  <svg viewBox={`0 0 ${size[0]} ${size[1]}`} className="pointer-events-none absolute inset-0 h-full w-full" data-testid="spectro-guides">
                    {GUIDES.filter((f) => f < img.nyquist).map((f) => (
                      <g key={f}>
                        <line x1={bx} x2={bx + bw} y1={yOf(f)} y2={yOf(f)} stroke="#fde047" strokeWidth={1} strokeDasharray="6 4" opacity={0.85} />
                        <text x={bx + bw - 4} y={yOf(f) - 3} textAnchor="end" fontSize={12} fill="#fde047" stroke="#000" strokeWidth={3} paintOrder="stroke">
                          {fmtNumber(f / 1000, f % 1000 ? 2 : 0)} kHz
                        </text>
                      </g>
                    ))}
                    {isCurrent && (
                      <line ref={cursor} data-testid="spectro-cursor" x1={bx} x2={bx} y1={by} y2={by + bh} stroke="#fff" strokeWidth={2} opacity={0.9} />
                    )}
                    {d?.cutoff_hz != null && d.cutoff_hz < img.nyquist * 0.995 && (
                      <g>
                        <line x1={bx} x2={bx + bw} y1={yOf(d.cutoff_hz)} y2={yOf(d.cutoff_hz)} stroke="#22d3ee" strokeWidth={1.5} />
                        <text x={bx + 4} y={yOf(d.cutoff_hz) - 3} fontSize={12} fill="#22d3ee" stroke="#000" strokeWidth={3} paintOrder="stroke">
                          {t("common.cutoffDetected", { value: formatKhz(d.cutoff_hz) })}
                        </text>
                      </g>
                    )}
                  </svg>
                )}
              </div>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-zinc-500 dark:text-zinc-400">
            {onPlay && (
              <>
                <Button
                  size="sm"
                  icon={isCurrent && player.playing ? Pause : Play}
                  data-testid="spectro-play"
                  onClick={() => (isCurrent ? player.toggle() : onPlay(track.id))}
                >
                  {isCurrent && player.playing ? t("player.pause") : t("player.play")}
                </Button>
                <span className="tabular-nums" data-testid="spectro-time">
                  {formatDuration(isCurrent ? time : 0)} / {formatDuration(dur)}
                </span>
                <span>{t("player.seekHint")}</span>
              </>
            )}
            <span>{t("common.yellowLinesReference")}</span>
            {img && (
              <SpectrumDetails name={t("workspace.spectrogram")} rows={[
                [t("spectrum.signal"), t("spectrum.legacyMethod")],
                [t("spectrum.time"), t("spectrum.legacyTime", { duration: fmtNumber(dur, 3), columns: fmtNumber(bw) })],
                [t("spectrum.format"), t("spectrum.legacyFormat", { rate: fmtNumber(track.sample_rate) })],
                [t("spectrum.fft"), t("spectrum.dspFft", {
                  n: fmtNumber(img.fftSize),
                  window: t("spectrum.hannSymmetric"),
                  ms: fmtNumber(1000 * img.fftSize / track.sample_rate, 2),
                  bin: fmtNumber(track.sample_rate / img.fftSize, 2),
                })],
                [t("spectrum.frequency"), t("spectrum.legacyFrequency", { max: formatKhz(img.nyquist) })],
                [t("spectrum.scale"), t("spectrum.legacyScale", { low: img.floor })],
              ]} />
            )}
          </div>

          <div className="rounded-control border border-zinc-200 p-3 text-sm dark:border-zinc-700" data-testid="spectro-verdict">
            {a?.status === "done" && d ? (
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={VERDICT_TONE[d.verdict]} data-analysis={d.verdict}>
                    <VerdictIcon verdict={d.verdict} />
                    {VERDICT_LABEL[d.verdict]}
                  </Badge>
                  <span className="text-zinc-500 dark:text-zinc-400">{t("workspace.confidenceLevel", { level: CONFIDENCE_LABEL[d.confidence] ?? "" })}</span>
                  {d.findings.length > 1 && <span className="text-zinc-500 dark:text-zinc-400">· {t("common.detected", { list: d.findings.map((f) => VERDICT_LABEL[f]).join(", ") })}</span>}
                </div>
                <p>{t.msg(d.explanation)}</p>
                <p className="text-xs text-zinc-500 dark:text-zinc-400">
                  {t("common.cutoffValue", { value: formatKhz(d.cutoff_hz) })}
                  {d.steepness_db_khz != null ? ` · ${t("common.steepness", { value: d.steepness_db_khz })}${d.brick_wall ? t("common.sharpCutoff") : ""}` : ""}
                  {d.bits.effective != null ? ` · ${t("common.effectiveBits", { effective: d.bits.effective, nominal: d.bits.nominal })}` : ""} · {t("common.windowsAnalysed", { n: d.windows })}
                </p>
              </div>
            ) : a?.status === "error" ? (
              <p className="text-red-700 dark:text-red-400">{t("common.analysisFailedMsg", { message: t.msg(a.message) })}</p>
            ) : (
              <div className="flex items-center gap-3">
                <span className="text-zinc-500 dark:text-zinc-400">{a?.status === "running" ? t("common.analysing") : t("common.trackNotAnalysed")}</span>
                <Button disabled={run.isPending || a?.status === "running"} onClick={() => run.mutate({ track_ids: [track.id] })}>
                  {t("common.analyseThisTrack")}
                </Button>
              </div>
            )}
            <p className="mt-2 text-xs text-zinc-500 dark:text-zinc-400">{heuristicNote()}</p>
          </div>
        </>
      )}
    </Dialog>
  );
}

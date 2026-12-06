import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { TrackRow } from "../api/types";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { CONFIDENCE_LABEL, HEURISTIC_NOTE, VERDICT_LABEL, formatDuration, formatKhz, isSuspectVerdict } from "../lib";

const GUIDES = [16000, 19500, 20000, 22050, 24000];
const W = 1000;
const H = 500;

interface Loaded {
  url: string;
  box: [number, number, number, number];
  nyquist: number;
}

/** The spectrogram of one track (ffmpeg PNG) with a frequency guide and the analysis verdict. */
export function SpectrogramDialog({ track, onClose }: { track: TrackRow | null; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [img, setImg] = useState<Loaded | null>(null);
  const [size, setSize] = useState<[number, number] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false); // 503: no free process slot, retry offered
  const [attempt, setAttempt] = useState(0);
  const run = useAnalysisRun();
  const id = track?.id;

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (track && !d.open) d.showModal();
    if (!track && d.open) d.close();
  }, [track]);

  useEffect(() => {
    setImg(null);
    setSize(null);
    setError(null);
    setBusy(false);
    if (id === undefined) return;
    const ctl = new AbortController();
    let url: string | null = null;
    fetch(api.spectrogramUrl(id, W, H), { signal: ctl.signal })
      .then(async (r) => {
        if (!r.ok) {
          if (r.status === 503) setBusy(true);
          const body = await r.json().catch(() => null);
          throw new Error(body?.detail ?? `Errore ${r.status}`);
        }
        const box = (r.headers.get("X-Plot-Box") ?? "").split(",").map(Number) as [number, number, number, number];
        const nyquist = Number(r.headers.get("X-Nyquist"));
        url = URL.createObjectURL(await r.blob());
        setImg({ url, box, nyquist });
      })
      .catch((e) => {
        if (!ctl.signal.aborted) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      ctl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, attempt]);

  const a = track?.analysis;
  const d = a?.data ?? null;
  const [bx, by, bw, bh] = img?.box ?? [0, 0, 0, 0];
  const yOf = (hz: number) => by + bh * (1 - hz / (img?.nyquist ?? 1));

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      data-testid="spectrogram-dialog"
      className="m-auto w-[min(96vw,1400px)] rounded-lg border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
    >
      {track && (
        <div className="space-y-3 p-5">
          <div className="flex items-start gap-3">
            <div className="min-w-0 flex-1">
              <h2 className="truncate text-lg font-semibold">Spettrogramma · {track.filename}</h2>
              <p className="text-sm text-zinc-600 dark:text-zinc-400" data-testid="spectro-info">
                FLAC {(track.sample_rate / 1000).toFixed(track.sample_rate % 1000 ? 1 : 0)} kHz / {track.bit_depth} bit ·{" "}
                {track.channels === 2 ? "stereo" : `${track.channels} ch`} · {formatDuration(track.duration)} · Nyquist {formatKhz(track.sample_rate / 2)}
              </p>
            </div>
            <button className="btn" onClick={onClose}>
              Chiudi
            </button>
          </div>

          <div className="overflow-auto rounded border border-zinc-200 bg-black dark:border-zinc-700" style={{ maxHeight: "60vh" }}>
            {error && (
              <p className="p-4 text-sm text-red-400">
                {error}
                {busy && (
                  <button className="btn ml-3" data-testid="spectrogram-retry" onClick={() => setAttempt((n) => n + 1)}>
                    Riprova
                  </button>
                )}
              </p>
            )}
            {!img && !error && <p className="p-4 text-sm text-zinc-300">Generazione dello spettrogramma…</p>}
            {img && (
              <div className="relative inline-block min-w-full" data-testid="spectro-image">
                <img
                  src={img.url}
                  alt={`Spettrogramma di ${track.filename}`}
                  className="block h-auto w-full"
                  onLoad={(e) => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])}
                />
                {size && (
                  <svg viewBox={`0 0 ${size[0]} ${size[1]}`} className="pointer-events-none absolute inset-0 h-full w-full" data-testid="spectro-guides">
                    {GUIDES.filter((f) => f < img.nyquist).map((f) => (
                      <g key={f}>
                        <line x1={bx} x2={bx + bw} y1={yOf(f)} y2={yOf(f)} stroke="#fde047" strokeWidth={1} strokeDasharray="6 4" opacity={0.85} />
                        <text x={bx + bw - 4} y={yOf(f) - 3} textAnchor="end" fontSize={12} fill="#fde047" stroke="#000" strokeWidth={3} paintOrder="stroke">
                          {String(f / 1000).replace(".", ",")} kHz
                        </text>
                      </g>
                    ))}
                    {d?.cutoff_hz != null && d.cutoff_hz < img.nyquist * 0.995 && (
                      <g>
                        <line x1={bx} x2={bx + bw} y1={yOf(d.cutoff_hz)} y2={yOf(d.cutoff_hz)} stroke="#22d3ee" strokeWidth={1.5} />
                        <text x={bx + 4} y={yOf(d.cutoff_hz) - 3} fontSize={12} fill="#22d3ee" stroke="#000" strokeWidth={3} paintOrder="stroke">
                          taglio rilevato {formatKhz(d.cutoff_hz)}
                        </text>
                      </g>
                    )}
                  </svg>
                )}
              </div>
            )}
          </div>
          <p className="text-xs text-zinc-500">
            Linee gialle: frequenze di riferimento (16, 19,5, 20, 22,05, 24 kHz, quelle sotto la frequenza di Nyquist). Linea azzurra: taglio rilevato dall&apos;analisi.
          </p>

          <div className="rounded-md border border-zinc-200 p-3 text-sm dark:border-zinc-700" data-testid="spectro-verdict">
            {a?.status === "done" && d ? (
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`badge ${isSuspectVerdict(d.verdict) ? "!bg-amber-100 !text-amber-800 dark:!bg-amber-900/40 dark:!text-amber-300" : ""}`} data-analysis={d.verdict}>
                    {VERDICT_LABEL[d.verdict]}
                  </span>
                  <span className="text-zinc-500">confidenza {CONFIDENCE_LABEL[d.confidence]}</span>
                  {d.findings.length > 1 && <span className="text-zinc-500">· rilevati: {d.findings.map((f) => VERDICT_LABEL[f]).join(", ")}</span>}
                </div>
                <p>{d.explanation}</p>
                <p className="text-xs text-zinc-500">
                  Taglio {formatKhz(d.cutoff_hz)}
                  {d.steepness_db_khz != null ? ` · pendenza ${d.steepness_db_khz} dB/kHz${d.brick_wall ? " (taglio netto)" : ""}` : ""}
                  {d.bits.effective != null ? ` · bit effettivi ${d.bits.effective}/${d.bits.nominal}` : ""} · {d.windows} finestre analizzate
                </p>
              </div>
            ) : a?.status === "error" ? (
              <p className="text-red-600">Analisi non riuscita: {a.message}</p>
            ) : (
              <div className="flex items-center gap-3">
                <span className="text-zinc-500">{a?.status === "running" ? "Analisi in corso…" : "Traccia non ancora analizzata."}</span>
                <button className="btn" disabled={run.isPending || a?.status === "running"} onClick={() => run.mutate({ track_ids: [track.id] })}>
                  Analizza questa traccia
                </button>
              </div>
            )}
            <p className="mt-2 text-xs text-zinc-500">{HEURISTIC_NOTE}</p>
          </div>
        </div>
      )}
    </dialog>
  );
}

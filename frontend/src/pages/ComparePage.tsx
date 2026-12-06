import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { CompareRef, CompareWsTrack } from "../api/types";
import { CompareDetail, VerdictBadge } from "../components/CompareDetail";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { inputCls } from "../components/SelectField";
import { toast } from "../components/Toast";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const mb = (n: number) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
const trackLabel = (t: { title: string; album: string; disc: string; track: string }) => `${t.album || "?"} · ${t.disc ? `${t.disc}-` : ""}${t.track || "?"} · ${t.title || "(senza titolo)"}`;

function Section({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <section className="card p-4" data-testid={`cmp-step-${n}`}>
      <h2 className="mb-3 flex items-center gap-2 text-base font-semibold">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-indigo-600 text-xs text-white">{n}</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

// ------------------------------------------------------------------ step 1: references

function ExportBrowser({ onAdd, busy }: { onAdd: (paths: string[]) => void; busy: boolean }) {
  const [path, setPath] = useState("");
  const [sel, setSel] = useState<Set<string>>(new Set());
  const q = useQuery({ queryKey: ["compare-browse", path], queryFn: () => api.compareBrowse(path), retry: false });
  useEffect(() => setSel(new Set()), [path]);
  const d = q.data;
  const toggle = (p: string) =>
    setSel((s) => {
      const n = new Set(s);
      if (n.has(p)) n.delete(p);
      else n.add(p);
      return n;
    });
  return (
    <div className="space-y-2" data-testid="cmp-browser">
      <p className="break-all font-mono text-xs text-zinc-500" data-testid="cmp-browser-path">
        {path === "" ? "Radici di export (sola lettura)" : d?.path ?? path}
      </p>
      {q.error && <p className="text-sm text-red-600">{q.error.message}</p>}
      <ul className="max-h-64 divide-y divide-zinc-100 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
        {path !== "" && (
          <li>
            <button className="w-full px-3 py-1.5 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60" onClick={() => setPath(d?.parent ?? "")}>
              <span aria-hidden>↩</span> {d?.is_root ? "Tutte le radici" : "Su di un livello"}
            </button>
          </li>
        )}
        {(d?.entries ?? []).map((e) => (
          <li key={e.path} className="flex items-center gap-2 px-3 py-1 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60">
            {path !== "" && <input type="checkbox" aria-label={`Seleziona ${e.name}`} checked={sel.has(e.path)} onChange={() => toggle(e.path)} />}
            {e.dir ? (
              <button className="min-w-0 flex-1 truncate text-left" onClick={() => setPath(e.path)}>
                <span aria-hidden>📁</span> {e.name}
              </button>
            ) : (
              <span className="min-w-0 flex-1 truncate">
                <span aria-hidden>🎵</span> {e.name}
              </span>
            )}
            {!e.dir && <span className="text-xs text-zinc-500">{mb(e.size)}</span>}
          </li>
        ))}
        {d && d.entries.length === 0 && <li className="px-3 py-2 text-sm text-zinc-500">Nessun file .mp3/.flac né sottocartelle.</li>}
      </ul>
      <div className="flex flex-wrap gap-2">
        <button className="btn" disabled={busy || sel.size === 0} onClick={() => onAdd([...sel])} data-testid="cmp-add-selected">
          Aggiungi selezionati ({sel.size})
        </button>
        {path !== "" && d && !d.is_root && (
          <button className="btn" disabled={busy} onClick={() => onAdd([d.path])} data-testid="cmp-add-folder">
            Aggiungi tutta questa cartella
          </button>
        )}
      </div>
    </div>
  );
}

function DropZone({ onFiles, busy }: { onFiles: (f: File[]) => void; busy: boolean }) {
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  return (
    <div
      data-testid="cmp-dropzone"
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        onFiles([...e.dataTransfer.files]);
      }}
      className={`flex h-full min-h-40 flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-4 text-center text-sm ${over ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-950/30" : "border-zinc-300 dark:border-zinc-700"}`}
    >
      <p>Trascina qui file .mp3 o .flac</p>
      <p className="text-xs text-zinc-500">oppure</p>
      <button className="btn" disabled={busy} onClick={() => input.current?.click()}>
        Scegli file…
      </button>
      <input ref={input} type="file" multiple accept=".mp3,.flac,audio/mpeg,audio/flac" className="hidden" data-testid="cmp-file-input" onChange={(e) => onFiles([...(e.target.files ?? [])])} />
      <p className="text-xs text-zinc-500">Max 300 MB per file. I file caricati restano nella sessione per al massimo 24 ore.</p>
    </div>
  );
}

// ------------------------------------------------------------------ step 2: matching

function TrackPicker({ tracks, value, onPick }: { tracks: CompareWsTrack[]; value: CompareWsTrack | undefined; onPick: (id: number | null) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const shown = useMemo(() => {
    const t = text.trim().toLowerCase();
    const list = t ? tracks.filter((x) => `${x.album} ${x.artist} ${x.title} ${x.track}`.toLowerCase().includes(t)) : tracks;
    return list.slice(0, 60);
  }, [tracks, text]);
  return (
    <div className="relative min-w-64">
      <input
        className={inputCls}
        data-testid="cmp-track-search"
        placeholder="Cerca traccia…"
        value={open ? text : value ? trackLabel(value) : ""}
        onFocus={() => {
          setOpen(true);
          setText("");
        }}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
      />
      {open && (
        <ul className="absolute z-30 mt-1 max-h-64 w-[28rem] max-w-[80vw] overflow-auto rounded-md border border-zinc-200 bg-white text-sm shadow-lg dark:border-zinc-700 dark:bg-zinc-900">
          <li>
            <button className="w-full px-3 py-1.5 text-left text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800" onMouseDown={() => onPick(null)}>
              — nessun abbinamento —
            </button>
          </li>
          {shown.map((t) => (
            <li key={t.id}>
              <button className="w-full px-3 py-1.5 text-left hover:bg-zinc-100 dark:hover:bg-zinc-800" onMouseDown={() => onPick(t.id)} data-track-option={t.id}>
                {trackLabel(t)} <span className="text-xs text-zinc-500">{t.artist}</span>
              </button>
            </li>
          ))}
          {shown.length === 0 && <li className="px-3 py-2 text-zinc-500">Nessun risultato.</li>}
        </ul>
      )}
    </div>
  );
}

function Confidence({ v }: { v: number }) {
  const tone = v >= 0.85 ? "bg-green-500" : v >= 0.5 ? "bg-amber-500" : "bg-red-500";
  return (
    <div className="flex items-center gap-2" title={`${Math.round(v * 100)}%`}>
      <div className="h-1.5 w-16 overflow-hidden rounded bg-zinc-200 dark:bg-zinc-800">
        <div className={`h-full ${tone}`} style={{ width: `${Math.round(v * 100)}%` }} />
      </div>
      <span className="text-xs tabular-nums">{Math.round(v * 100)}%</span>
    </div>
  );
}

function MatchTable({ refs, tracks, disabled, onChange }: { refs: CompareRef[]; tracks: CompareWsTrack[]; disabled: boolean; onChange: () => void }) {
  const byId = useMemo(() => new Map(tracks.map((t) => [t.id, t])), [tracks]);
  const act = useMutation({
    mutationFn: (v: { id: string; body: { track_id?: number | null; included?: boolean; clear?: boolean } }) => api.compareMatch(v.id, v.body),
    onSuccess: onChange,
    onError: (e) => toast(errMsg(e), "error"),
  });
  const rm = useMutation({ mutationFn: (id: string) => api.compareRemove(id), onSuccess: onChange, onError: (e) => toast(errMsg(e), "error") });
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" data-testid="cmp-match-table">
        <thead className="text-left text-xs uppercase tracking-wide text-zinc-500">
          <tr>
            <th className="px-2 py-1">Includi</th>
            <th className="px-2 py-1">Riferimento</th>
            <th className="px-2 py-1">Tag del file</th>
            <th className="px-2 py-1">Traccia del workspace</th>
            <th className="px-2 py-1">Confidenza</th>
            <th className="px-2 py-1">Motivo</th>
            <th className="px-2 py-1" />
          </tr>
        </thead>
        <tbody>
          {refs.map((r) => (
            <tr key={r.id} className="border-t border-zinc-100 dark:border-zinc-800" data-ref={r.id} data-included={r.included}>
              <td className="px-2 py-1.5">
                <input type="checkbox" aria-label={`Includi ${r.name}`} checked={r.included} disabled={disabled || r.track_id === null} onChange={(e) => act.mutate({ id: r.id, body: { included: e.target.checked } })} />
              </td>
              <td className="px-2 py-1.5">
                <div className="font-medium">{r.name}</div>
                <div className="text-xs text-zinc-500">
                  <span className="badge !bg-zinc-200 !text-zinc-700 dark:!bg-zinc-800 dark:!text-zinc-300">{r.format.toUpperCase()}</span> {mb(r.size)} · {r.kind === "upload" ? "caricato" : r.display}
                </div>
              </td>
              <td className="px-2 py-1.5 text-xs">
                {r.info.album || "—"} · {r.info.disc ? `${r.info.disc}-` : ""}
                {r.info.track || "?"} · {r.info.title || "(senza titolo)"}
                <div className="text-zinc-500">{r.duration.toFixed(1)} s</div>
              </td>
              <td className="px-2 py-1.5">
                <TrackPicker
                  tracks={tracks}
                  value={r.track_id !== null ? byId.get(r.track_id) : undefined}
                  onPick={(id) => act.mutate({ id: r.id, body: id === null ? { clear: true } : { track_id: id } })}
                />
              </td>
              <td className="px-2 py-1.5">
                <Confidence v={r.confidence} />
              </td>
              <td className="px-2 py-1.5 text-xs text-zinc-600 dark:text-zinc-400">
                {r.reason}
                {r.manual && <span className="badge ml-1">manuale</span>}
              </td>
              <td className="px-2 py-1.5">
                <button className="btn" disabled={disabled} onClick={() => rm.mutate(r.id)} aria-label={`Rimuovi ${r.name}`}>
                  Rimuovi
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------ results

function Card({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: string }) {
  return (
    <div className="card px-4 py-3">
      <div className="text-xs uppercase tracking-wide text-zinc-500">{label}</div>
      <div className={`text-2xl font-semibold tabular-nums ${tone ?? ""}`}>{value}</div>
      {sub && <div className="text-xs text-zinc-500">{sub}</div>}
    </div>
  );
}

function Results() {
  const q = useQuery({ queryKey: ["compare-report"], queryFn: api.compareReport });
  const [open, setOpen] = useState<string | null>(null);
  if (q.error) return <p className="text-sm text-red-600">{q.error.message}</p>;
  const r = q.data;
  if (!r) return <p className="text-sm text-zinc-500">Caricamento…</p>;
  const s = r.summary;
  const sgn = (v: number | null, u: string) => (v === null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)} ${u}`);
  return (
    <div className="space-y-4" data-testid="cmp-results">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Card label="Tracce confrontate" value={String(s.tracks)} sub={`profilo «${r.profile.name}»`} />
        <Card label="Equivalenti" value={`${s.counts.equivalent}`} sub={`${s.equivalent_pct}%`} tone="text-green-700 dark:text-green-400" />
        <Card label="Differenze metadati" value={`${s.counts.metadata_differences}`} tone="text-amber-700 dark:text-amber-400" />
        <Card label="Differenze audio" value={`${s.counts.audio_differences + s.counts.error}`} tone="text-red-700 dark:text-red-400" />
        <Card label="Fedeltà (ΔSNR medio)" value={sgn(s.mean_delta_snr_db, "dB")} sub={`SNR medio: rif. ${s.mean_snr_ref_db ?? "—"} dB · FlacFlow ${s.mean_snr_ours_db ?? "—"} dB · Δ loudness medio ${sgn(s.mean_delta_lufs, "LU")}`} />
      </div>
      <p className="text-xs text-zinc-500">
        Soglie: ΔSNR ≤ {r.thresholds.snr_tolerance_db} dB, Δ loudness ≤ {r.thresholds.lufs_tolerance} LU.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid="cmp-result-table">
          <thead className="text-left text-xs uppercase tracking-wide text-zinc-500">
            <tr>
              <th className="px-2 py-1" />
              <th className="px-2 py-1">Traccia</th>
              <th className="px-2 py-1">Formato</th>
              <th className="px-2 py-1">Verdetto</th>
              <th className="px-2 py-1">Cause principali</th>
              <th className="px-2 py-1">ΔSNR</th>
              <th className="px-2 py-1">ΔLUFS</th>
            </tr>
          </thead>
          <tbody>
            {r.items.map((it) => {
              const causes = [...it.verdict.audio_causes, ...it.verdict.metadata_causes];
              return (
                <Fragment key={it.ref_id}>
                  <tr className="cursor-pointer border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/50" onClick={() => setOpen(open === it.ref_id ? null : it.ref_id)} data-result={it.ref_id} data-verdict={it.verdict.verdict}>
                    <td className="px-2 py-1.5">{open === it.ref_id ? "▾" : "▸"}</td>
                    <td className="px-2 py-1.5">
                      <div className="font-medium">{it.match.track?.title || it.name}</div>
                      <div className="text-xs text-zinc-500">{it.name}</div>
                    </td>
                    <td className="px-2 py-1.5">{it.kind.toUpperCase()}</td>
                    <td className="px-2 py-1.5">
                      <VerdictBadge kind={it.verdict.verdict} label={it.verdict.label} />
                    </td>
                    <td className="px-2 py-1.5 text-xs text-zinc-600 dark:text-zinc-400">{it.error ?? (causes.join(" · ") || "—")}</td>
                    <td className="px-2 py-1.5 font-mono text-xs">{it.audio?.delta_snr_db !== undefined ? sgn(it.audio.delta_snr_db, "dB") : "—"}</td>
                    <td className="px-2 py-1.5 font-mono text-xs">{it.audio?.delta_lufs !== undefined ? sgn(it.audio.delta_lufs, "LU") : "—"}</td>
                  </tr>
                  {open === it.ref_id && (
                    <tr className="bg-zinc-50/60 dark:bg-zinc-900/60">
                      <td colSpan={7}>
                        <CompareDetail item={it} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ page

export function ComparePage() {
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["compare-session"], queryFn: api.compareState, refetchInterval: (q) => (q.state.data?.status === "running" ? 1500 : false) });
  const s = st.data;
  const wsOpen = s?.workspace_open ?? false;
  const tracks = useQuery({ queryKey: ["compare-tracks"], queryFn: api.compareTracks, enabled: wsOpen });
  const [profile, setProfile] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["compare-session"] });
    void qc.invalidateQueries({ queryKey: ["compare-report"] });
  };
  useEffect(() => {
    if (profile === null && s?.profiles?.length) setProfile(s.profile_id ?? s.profiles[0]?.id ?? null);
  }, [s, profile]);

  const addPaths = async (paths: string[]) => {
    setBusy(true);
    try {
      const r = await api.compareAdd(paths);
      toast(`${r.added} file aggiunti${r.skipped.length ? `, ${r.skipped.length} scartati` : ""}`, r.skipped.length ? "error" : "info");
    } catch (e) {
      toast(errMsg(e), "error");
    } finally {
      setBusy(false);
      refresh();
    }
  };
  const upload = async (files: File[]) => {
    setBusy(true);
    let added = 0;
    for (const f of files) {
      try {
        const r = await api.compareUpload(f);
        added += r.added;
        for (const e of r.errors) toast(`${e.name}: ${e.error}`, "error");
      } catch (e) {
        toast(`${f.name}: ${errMsg(e)}`, "error");
      }
    }
    setBusy(false);
    if (added) toast(`${added} file caricati`);
    refresh();
  };
  const run = useMutation({ mutationFn: () => api.compareRun(profile), onSuccess: refresh, onError: (e) => toast(errMsg(e), "error") });
  const cancel = useMutation({ mutationFn: api.compareCancel, onSuccess: refresh });
  const discard = useMutation({
    mutationFn: api.compareDiscard,
    onMutate: () => setDiscarding(true),
    onError: (e) => {
      setDiscarding(false);
      toast(errMsg(e), "error");
    },
    onSuccess: async () => {
      qc.removeQueries({ queryKey: ["compare-report"] });
      await qc.invalidateQueries({ queryKey: ["compare-session"] });
      setDiscarding(false);
      toast("Sessione scartata, file temporanei eliminati");
    },
  });
  const rematch = useMutation({ mutationFn: api.compareRematch, onSuccess: refresh });

  if (!s) return <p className="text-sm text-zinc-500">Caricamento…</p>;
  const running = s.status === "running";
  const refs = s.refs;
  const included = refs.filter((r) => r.included).length;
  const p = s.progress;

  return (
    <div className="space-y-4" data-testid="compare-page">
      <div>
        <h1 className="text-xl font-semibold">Confronto con il flusso precedente</h1>
        <p className="mt-1 max-w-4xl text-sm text-zinc-600 dark:text-zinc-400">
          Confronta file MP3/FLAC prodotti con altri strumenti con quello che produrrebbe FlacFlow dalla stessa sorgente. Due MP3 della stessa sorgente non sono mai identici byte per byte (dither, versione di lame):
          la metrica chiave è la <b>fedeltà rispetto alla sorgente FLAC</b> (SNR del residuo), non l'uguaglianza dei file. I riferimenti non vengono mai modificati.
        </p>
      </div>
      {!wsOpen ? (
        <div className="card p-4 text-sm" data-testid="cmp-no-workspace">
          Il confronto richiede un workspace aperto: i riferimenti vengono abbinati alle sue tracce.{" "}
          <Link to="/" className="text-indigo-700 underline dark:text-indigo-300">
            Apri un workspace
          </Link>
          .
        </div>
      ) : (
        <>
          <Section n={1} title="Riferimenti">
            <div className="grid gap-4 md:grid-cols-2">
              <DropZone onFiles={(f) => void upload(f)} busy={busy || running} />
              <ExportBrowser onAdd={(paths) => void addPaths(paths)} busy={busy || running} />
            </div>
          </Section>
          <Section n={2} title="Abbinamento alle tracce del workspace">
            {refs.length === 0 ? (
              <p className="text-sm text-zinc-500">Nessun riferimento aggiunto.</p>
            ) : (
              <div className="space-y-2">
                <MatchTable refs={refs} tracks={tracks.data ?? []} disabled={running} onChange={refresh} />
                <button className="btn" disabled={running} onClick={() => rematch.mutate()}>
                  Ricalcola abbinamenti
                </button>
              </div>
            )}
          </Section>
          <Section n={3} title="Profilo e confronto">
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-sm">
                Profilo di export
                <select className={`${inputCls} !w-auto`} value={profile ?? ""} onChange={(e) => setProfile(Number(e.target.value))} disabled={running} data-testid="cmp-profile">
                  {(s.profiles ?? []).map((pr) => (
                    <option key={pr.id} value={pr.id}>
                      {pr.name}
                    </option>
                  ))}
                </select>
              </label>
              <span className="text-xs text-zinc-500">Per i riferimenti MP3 valgono le impostazioni MP3 del profilo, per i FLAC quelle FLAC (copertina, ReplayGain).</span>
              {running ? (
                <button className="btn btn-danger" onClick={() => cancel.mutate()} data-testid="cmp-cancel">
                  Annulla
                </button>
              ) : (
                <button className="btn btn-primary" disabled={included === 0 || profile === null} onClick={() => run.mutate()} data-testid="cmp-run">
                  Confronta {included} {included === 1 ? "coppia" : "coppie"}
                </button>
              )}
            </div>
            {running && p && (
              <div className="mt-3 space-y-1" data-testid="cmp-progress">
                <div className="h-2 w-full overflow-hidden rounded bg-zinc-200 dark:bg-zinc-800">
                  <div className="h-full bg-indigo-600 transition-all" style={{ width: `${p.total ? Math.round((p.done / p.total) * 100) : 0}%` }} />
                </div>
                <p className="text-xs text-zinc-600 dark:text-zinc-400">
                  {p.done}/{p.total} · {p.stage ?? ""} {p.current ? `· ${p.current}` : ""}
                </p>
              </div>
            )}
            {s.status === "error" && <p className="mt-2 text-sm text-red-600">{s.message}</p>}
            {s.status === "cancelled" && <p className="mt-2 text-sm text-amber-700">Confronto annullato.</p>}
          </Section>
          {s.has_results && !discarding && (
            <Section n={4} title="Risultati">
              <div className="mb-3 flex flex-wrap gap-2">
                <a className="btn" href={api.compareReportDownloadUrl} download data-testid="cmp-download">
                  Scarica report JSON
                </a>
                <button className="btn" onClick={() => setConfirmDiscard(true)} data-testid="cmp-discard">
                  Scarta sessione
                </button>
              </div>
              <Results />
            </Section>
          )}
          {!s.has_results && s.exists && refs.length > 0 && (
            <button className="btn" onClick={() => setConfirmDiscard(true)} data-testid="cmp-discard">
              Scarta sessione
            </button>
          )}
        </>
      )}
      <ConfirmDialog
        open={confirmDiscard}
        title="Scartare la sessione?"
        message="I file caricati e gli export temporanei di FlacFlow vengono eliminati. I file nelle cartelle di export non vengono toccati."
        confirmLabel="Scarta"
        danger
        onConfirm={() => {
          setConfirmDiscard(false);
          discard.mutate();
        }}
        onCancel={() => setConfirmDiscard(false)}
      />
    </div>
  );
}

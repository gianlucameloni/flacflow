import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { AlertTriangle, Check, ChevronDown, ChevronRight, Play, Square, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { CleanupReport, Destination, ExportPlan, PreviousExport, PreviousReport, ReplayGainReport, RunAlbum } from "../api/types";
import { CleanupDialog } from "../components/CleanupDialog";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { toast } from "../components/Toast";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Field } from "../components/ui/Field";
import { PageHeader } from "../components/ui/PageHeader";
import { Segmented } from "../components/ui/Tabs";
import { Spinner } from "../components/ui/Spinner";
import { usePersistentState } from "../hooks/usePersistentState";
import { fmtDateTime, plural } from "../lib";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

function Bar({ done, total, tone = "indigo" }: { done: number; total: number; tone?: "indigo" | "red" | "amber" }) {
  const pct = total ? Math.round((done / total) * 100) : 0;
  const color = tone === "red" ? "bg-red-500" : tone === "amber" ? "bg-amber-500" : "bg-indigo-600";
  return (
    <div className="h-2 w-full overflow-hidden rounded bg-zinc-200 dark:bg-zinc-800" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-full ${color} transition-all`} style={{ width: `${pct}%` }} />
    </div>
  );
}

const STATUS_LABEL: Record<string, string> = {
  running: "In corso",
  done: "Completato",
  cancelled: "Interrotto",
  error: "Errore",
  interrupted: "Interrotto",
};

function fmtEta(s: number | null) {
  if (s == null) return "";
  return s < 60 ? `~${s} s` : `~${Math.round(s / 60)} min`;
}

// ------------------------------------------------------------------ setup + plan

function PlanTable({
  plan,
  albumNames,
  onForce,
}: {
  plan: ExportPlan;
  albumNames: Record<string, string>;
  onForce: (trackId: number, on: boolean) => void;
}) {
  const [filter, setFilter] = useState<"all" | "errors" | "existing">(plan.error_count ? "errors" : "all");
  const [dest, setDest] = useState<"all" | Destination>("all");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(300);
  // once the blocking errors are gone (e.g. every corrupt track forced) the "errors" view is empty
  useEffect(() => {
    if (plan.error_count === 0) setFilter((f) => (f === "errors" ? "all" : f));
  }, [plan.error_count]);
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const items = plan.items.map((i) => ({ ...i, kind: "track" as const, shared: false }));
    const covers = plan.covers.map((c) => ({
      track_id: -1,
      album_id: c.album_id,
      destination: c.destination,
      src_rel: "(copertina)",
      path: c.path,
      errors: c.errors,
      warnings: [] as string[],
      exists: c.exists,
      integrity: "ok" as const,
      forced: false,
      kind: "cover" as const,
      shared: c.shared,
    }));
    return [...items, ...covers].filter(
      (r) =>
        (dest === "all" || r.destination === dest) &&
        (filter === "all" || (filter === "errors" ? r.errors.length > 0 : r.exists)) &&
        (!needle || r.path.toLowerCase().includes(needle) || r.src_rel.toLowerCase().includes(needle)),
    );
  }, [plan, filter, dest, q]);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <Segmented
          size="sm"
          label="Filtro righe"
          value={filter}
          onChange={setFilter}
          items={[
            { value: "all", label: `Tutti (${plan.item_count})` },
            { value: "errors", label: `Errori (${plan.error_count})` },
            { value: "existing", label: `Esistenti (${plan.existing_count})` },
          ]}
        />
        {plan.destinations.length > 1 && (
          <Segmented
            size="sm"
            label="Destinazione"
            value={dest}
            onChange={setDest}
            items={[
              { value: "all", label: "FLAC + MP3" },
              { value: "flac", label: "FLAC" },
              { value: "mp3", label: "MP3" },
            ]}
          />
        )}
        <input className="input w-56" placeholder="Filtra…" aria-label="Filtra le righe" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card max-h-[28rem] overflow-auto" data-testid="plan-table">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-zinc-100 dark:bg-zinc-800">
            <tr>
              <th className="px-2 py-1">Sorgente</th>
              <th className="px-2 py-1">Destinazione</th>
              <th className="px-2 py-1" />
              <th className="px-2 py-1" />
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((r, idx) => (
              <tr key={`${r.destination}-${r.track_id}-${r.kind}-${idx}`} className={`border-t border-zinc-100 align-middle dark:border-zinc-800 ${r.errors.length ? "bg-red-50 dark:bg-red-950/30" : ""}`} data-error={r.errors.length > 0}>
                <td className="px-2 py-1 font-mono text-zinc-500 dark:text-zinc-400" title={albumNames[String(r.album_id)]}>
                  {r.src_rel}
                </td>
                <td className="px-2 py-1 font-mono">
                  <span className="mr-1 rounded bg-zinc-200 px-1 uppercase dark:bg-zinc-700">{r.destination}</span>
                  {r.path ? (
                    <span data-testid="plan-path">
                      <span className="text-zinc-500 dark:text-zinc-400">{(plan.bases[r.destination] ?? "").replace(/\/+$/, "")}/</span>
                      {r.path}
                    </span>
                  ) : (
                    <em className="text-red-700 dark:text-red-400">(nessun percorso)</em>
                  )}
                  {r.errors.map((e) => (
                    <div key={e} className="flex items-center gap-1 font-sans text-red-700 dark:text-red-400">
                      <X size={12} aria-hidden className="shrink-0" /> {e}
                    </div>
                  ))}
                  {r.warnings.map((e) => (
                    <div key={e} className="flex items-center gap-1 font-sans text-amber-700 dark:text-amber-400">
                      <AlertTriangle size={12} aria-hidden className="shrink-0" /> {e}
                    </div>
                  ))}
                </td>
                <td className="whitespace-nowrap px-2 py-1">
                  {r.exists && <Badge>esiste</Badge>}
                  {r.shared && (
                    <Badge title="Un'altra destinazione scrive già questo cover.jpg nella stessa cartella: viene scritto una sola volta.">
                      condiviso
                    </Badge>
                  )}
                </td>
                <td className="whitespace-nowrap px-2 py-1">
                  {r.kind === "track" && (r.integrity === "corrupt" || r.forced) && (
                    <label
                      className="inline-flex cursor-pointer items-center gap-1 rounded border border-red-300 bg-white px-1.5 py-0.5 font-sans text-red-700 dark:border-red-800 dark:bg-zinc-900 dark:text-red-400"
                      title="Esporta comunque questa traccia corrotta"
                    >
                      <input type="checkbox" data-testid="force-toggle" checked={r.forced} onChange={(e) => onForce(r.track_id, e.target.checked)} />
                      Forza
                    </label>
                  )}
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={4} className="px-2 py-4 text-center text-zinc-500 dark:text-zinc-400">
                  Nessuna riga.
                </td>
              </tr>
            )}
          </tbody>
        </table>
        {rows.length > limit && (
          <Button className="m-2" onClick={() => setLimit(limit + 500)}>
            Mostra altre {Math.min(500, rows.length - limit)} righe ({rows.length - limit} nascoste)
          </Button>
        )}
      </div>
    </div>
  );
}

const PREV_STATE: Record<string, { label: string; tip: string }> = {
  unchanged: { label: "invariato", tip: "Dimensione e sha256 coincidono con quanto scritto da FlacFlow: eliminabile." },
  modified: { label: "modificato dopo l'export", tip: "Il file è stato modificato dopo l'export: non verrà mai eliminato." },
  missing: { label: "già rimosso", tip: "Il file non esiste più: niente da eliminare." },
  target: { label: "nuovo percorso di un altro file", tip: "Il percorso è anche una destinazione di questo export: non verrà eliminato." },
  outside: { label: "fuori dalle radici", tip: "Il file è in una cartella che non è (più) dentro le radici di export consentite: non verrà mai toccato." },
};
const PROBABLE_TIP = "Probabile: cartella sorgente spostata/rinominata. Il file è attribuito a questa traccia solo dall'MD5 dell'audio, quindi non è mai selezionato in automatico: spuntalo per eliminarlo.";
const prevKey = (p: { destination: string; old_path: string }) => `${p.destination}:${p.old_path}`;

function PreviousSection({
  plan,
  del,
  setDel,
  excluded,
  setExcluded,
  md5In,
  setMd5In,
}: {
  plan: ExportPlan;
  del: Record<Destination, boolean>;
  setDel: (d: Record<Destination, boolean>) => void;
  excluded: Set<string>;
  setExcluded: (s: Set<string>) => void;
  md5In: Set<string>;
  setMd5In: (s: Set<string>) => void;
}) {
  const dests = plan.destinations.filter((d) => (plan.previous_exports[d] ?? []).length > 0);
  const [limit, setLimit] = useState(100);
  if (dests.length === 0) return null;
  const isProbable = (p: PreviousExport) => p.match === "md5";
  const isChecked = (p: PreviousExport) =>
    p.state === "unchanged" && (isProbable(p) ? md5In.has(prevKey(p)) : !excluded.has(prevKey(p)));
  const toggle = (p: PreviousExport, on: boolean) => {
    if (isProbable(p)) {
      // probable matches are opt-in: unchecked until the user ticks them
      const n = new Set(md5In);
      if (on) n.add(prevKey(p));
      else n.delete(prevKey(p));
      setMd5In(n);
      return;
    }
    const n = new Set(excluded);
    if (on) n.delete(prevKey(p));
    else n.add(prevKey(p));
    setExcluded(n);
  };
  return (
    <div className="space-y-3 rounded-md border border-sky-300 bg-sky-50 p-3 text-sm dark:border-sky-800 dark:bg-sky-950/30" data-testid="previous-exports">
      <div>
        <h3 className="font-semibold">Export precedenti in altri percorsi</h3>
        <p className="text-xs text-zinc-600 dark:text-zinc-400">
          Le stesse tracce risultano già esportate (da FlacFlow) in percorsi diversi da quelli nuovi. Di default restano dove sono. I file
          vengono eliminati solo dopo che i nuovi sono stati scritti e verificati, e solo se sono ancora identici a come li ha scritti FlacFlow.
        </p>
      </div>
      {dests.map((d) => {
        const list = plan.previous_exports[d];
        const deletable = list.filter((p) => p.state === "unchanged").length;
        const byAlbum = new Map<string, PreviousExport[]>();
        for (const p of list.slice(0, limit)) byAlbum.set(p.album_name, [...(byAlbum.get(p.album_name) ?? []), p]);
        return (
          <div key={d} className="space-y-1" data-testid={`previous-${d}`}>
            <label className="flex items-center gap-2 font-medium">
              <input
                type="checkbox"
                checked={del[d]}
                onChange={(e) => setDel({ ...del, [d]: e.target.checked })}
                data-testid={`delete-previous-${d}`}
                aria-label={`Elimina i vecchi ${d.toUpperCase()} in percorsi diversi`}
              />
              Elimina i vecchi {d.toUpperCase()} in percorsi diversi
              <Badge>
                {plural(list.length, "file", "file")}
                {deletable !== list.length ? `, ${plural(deletable, "eliminabile", "eliminabili")}` : ""}
              </Badge>
            </label>
            <div className="max-h-64 overflow-auto rounded border border-sky-200 bg-white dark:border-sky-900 dark:bg-zinc-900">
              {[...byAlbum.entries()].map(([album, rows]) => (
                <div key={album}>
                  <div className="sticky top-0 bg-zinc-100 px-2 py-0.5 text-xs font-medium dark:bg-zinc-800">{album}</div>
                  <ul>
                    {rows.map((p) => {
                      const st = PREV_STATE[p.state]!;
                      const can = p.state === "unchanged";
                      return (
                        <li key={prevKey(p)} className="flex items-center gap-2 border-t border-zinc-100 px-2 py-1 text-xs dark:border-zinc-800" data-state={p.state}>
                          {del[d] && (
                            <input
                              type="checkbox"
                              className="mt-0.5"
                              disabled={!can}
                              checked={isChecked(p)}
                              onChange={(e) => toggle(p, e.target.checked)}
                              title={can ? (isProbable(p) ? PROBABLE_TIP : "Elimina questo file") : st.tip}
                              aria-label={`Elimina ${p.old_path}`}
                            />
                          )}
                          <div className="min-w-0 flex-1 font-mono">
                            <div className="break-all">
                              {p.kind === "cover" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(copertina)</span>}
                              {p.old_path}
                            </div>
                            <div className="break-all text-zinc-500 dark:text-zinc-400">→ {p.new_path}</div>
                          </div>
                          {isProbable(p) && (
                            <Badge title={PROBABLE_TIP} data-testid="prev-probable" tone="info">
                              probabile
                            </Badge>
                          )}
                          <Badge
                            title={`${st.tip}${p.exported_at ? ` Esportato il ${fmtDateTime(p.exported_at)}.` : ""}`}
                            tone={p.state === "modified" ? "warn" : "neutral"}
                          >
                            {st.label}
                          </Badge>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))}
              {list.length > limit && (
                <Button className="m-2" onClick={() => setLimit(limit + 200)}>
                  Mostra altri {Math.min(200, list.length - limit)} ({list.length - limit} nascosti)
                </Button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function PreviousReportCard({ rep }: { rep: PreviousReport }) {
  const c = rep.counts;
  const label: Record<string, string> = { deleted: "eliminato", kept: "lasciato", failed: "non riuscito", gone: "già rimosso" };
  const tone: Record<string, string> = {
    deleted: "text-green-700 dark:text-green-400",
    kept: "text-zinc-600 dark:text-zinc-400",
    failed: "text-red-700 dark:text-red-400",
    gone: "text-zinc-500 dark:text-zinc-400",
  };
  return (
    <div className="card space-y-2 p-4" data-testid="run-previous">
      <h3 className="text-sm font-semibold">Export precedenti in altri percorsi</h3>
      <div className="flex flex-wrap gap-x-6 text-sm">
        <span className="text-green-700 dark:text-green-400">{c.deleted} eliminati</span>
        <span>{c.kept} lasciati dove sono</span>
        {c.failed > 0 && <span className="font-medium text-red-700 dark:text-red-400">{c.failed} non riusciti</span>}
        {c.gone > 0 && <span className="text-zinc-500 dark:text-zinc-400">{c.gone} già rimossi</span>}
      </div>
      <ul className="max-h-72 space-y-0.5 overflow-auto text-xs">
        {rep.items.map((i) => (
          <li key={`${i.destination}${i.old_path}${i.id}`} className="font-mono">
            <span className="mr-1 uppercase">{i.destination}</span>
            <span className="break-all">{i.old_path}</span>{" "}
            <span className={`font-sans ${tone[i.outcome]}`}>
              — {label[i.outcome]}
              {i.reason && i.outcome !== "gone" ? `: ${i.reason}` : ""}
            </span>
          </li>
        ))}
      </ul>
      {rep.truncated > 0 && <p className="text-xs text-zinc-500 dark:text-zinc-400">…e altri {rep.truncated}.</p>}
    </div>
  );
}

function ReplayGainCard({ rep }: { rep: ReplayGainReport }) {
  const g = (v: number | null) => (v === null ? "—" : `${v.toFixed(2)} dB`);
  return (
    <div className="card space-y-2 p-4" data-testid="run-replaygain">
      <h3 className="text-sm font-semibold">ReplayGain</h3>
      <ul className="space-y-0.5 text-xs">
        {rep.albums.map((a) => (
          <li key={a.album_id}>
            <span className="font-medium">{a.name}</span>{" "}
            <span className="text-zinc-600 dark:text-zinc-400">
              — tracce {a.tracks}, guadagno {g(a.track_gain_min)} … {g(a.track_gain_max)}
              {a.mode === "album" && `, album ${g(a.album_gain)}${a.album_peak !== null ? ` (picco ${a.album_peak.toFixed(6)})` : ""}`}
            </span>
          </li>
        ))}
      </ul>
      {rep.warnings.length > 0 && (
        <ul className="space-y-0.5 text-xs text-amber-700 dark:text-amber-400" data-testid="replaygain-warnings">
          {rep.warnings.map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Setup({ onStarted }: { onStarted: (id: number) => void }) {
  const qc = useQueryClient();
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums });
  const [profileId, setProfileId] = usePersistentState<number | null>("flacflow.exportProfile", null);
  const [dests, setDests] = useState<Record<Destination, boolean> | null>(null);
  const [selected, setSelected] = useState<Set<number> | null>(null);
  const [plan, setPlan] = useState<ExportPlan | null>(null);
  const [conflict, setConflict] = useState<"skip" | "overwrite" | null>(null);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  // corrupt tracks the user chose to export anyway (sent as force_tracks)
  const [forced, setForced] = useState<Set<number>>(new Set());
  const [forceAsk, setForceAsk] = useState<number | null>(null);
  // previous exports in other paths: delete switches (default off) and per-file opt-outs
  const [delPrev, setDelPrev] = useState<Record<Destination, boolean>>({ flac: false, mp3: false });
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  // probable (md5) matches the user explicitly ticked: never pre-selected
  const [md5In, setMd5In] = useState<Set<string>>(new Set());
  // keys of the previous exports shown by the last plan (survives setPlan(null))
  const prevKeys = useRef<Set<string> | null>(null);

  const profile = profiles.data?.find((p) => p.id === profileId) ?? profiles.data?.[0];
  useEffect(() => {
    if (profile) setDests({ flac: profile.flac.enabled, mp3: profile.mp3.enabled });
    setPlan(null);
  }, [profile?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const allIds = useMemo(() => (albums.data ?? []).map((a) => a.id), [albums.data]);
  const sel = selected ?? new Set(allIds);
  const activeDests = (["flac", "mp3"] as Destination[]).filter((d) => dests?.[d]);
  const invalidate = () => setPlan(null);

  const preview = useMutation({
    mutationFn: (force?: Set<number>) =>
      api.exportPlan({
        profile_id: profile!.id,
        destinations: activeDests,
        album_ids: sel.size === allIds.length ? null : [...sel],
        force_tracks: [...(force ?? forced)],
      }),
    onSuccess: (p) => {
      setPlan(p);
      setConflict(null);
      // A new plan must never silently widen the deletion set: keep the choices that still map
      // onto the new list, and switch a destination off when files appeared that were not there.
      const keys = new Set<string>();
      const fresh: Record<Destination, boolean> = { flac: false, mp3: false };
      for (const d of p.destinations)
        for (const x of p.previous_exports[d] ?? []) {
          const k = prevKey(x);
          keys.add(k);
          if (prevKeys.current === null || !prevKeys.current.has(k)) fresh[d] = true;
        }
      prevKeys.current = keys;
      setExcluded((s) => new Set([...s].filter((k) => keys.has(k))));
      setMd5In((s) => new Set([...s].filter((k) => keys.has(k))));
      setDelPrev((d) => ({ flac: d.flac && !fresh.flac, mp3: d.mp3 && !fresh.mp3 }));
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const fix = useMutation({
    mutationFn: (albumId: number) => api.fixAlbumArtist(albumId),
    onSuccess: () => {
      toast("ALBUMARTIST impostato (annullabile con ⌘Z)");
      void qc.invalidateQueries();
      preview.mutate(undefined);
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const start = useMutation({
    mutationFn: () =>
      api.startExport({
        profile_id: plan!.profile_id,
        destinations: plan!.destinations,
        album_ids: plan!.album_ids,
        token: plan!.token,
        conflict,
        force_tracks: [...forced],
        delete_previous: {
          flac: delPrev.flac,
          mp3: delPrev.mp3,
          exclude: [...excluded],
          include_md5: [...md5In],
        },
      }),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ["export-runs"] });
      onStarted(r.id);
    },
    onError: (e) => {
      toast(errMsg(e), "error");
      setPlan(null);
    },
  });

  if (profiles.isLoading || albums.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  if (!profile) return <p className="text-sm text-zinc-500 dark:text-zinc-400">Nessun profilo di export: creane uno in Impostazioni.</p>;
  const toggleAlbum = (id: number) => {
    const n = new Set(sel);
    if (n.has(id)) n.delete(id);
    else n.add(id);
    setSelected(n);
    invalidate();
  };
  const setForce = (trackId: number, on: boolean) => {
    const n = new Set(forced);
    if (on) n.add(trackId);
    else n.delete(trackId);
    setForced(n);
    preview.mutate(n); // the plan token depends on the forced set
  };
  const canPreview = activeDests.length > 0 && sel.size > 0 && !preview.isPending;
  const canStart = plan && plan.ok && (plan.existing_count === 0 || conflict !== null) && !start.isPending;

  return (
    <div className="space-y-4">
      <div className="card space-y-4 p-4">
        <div className="flex flex-wrap items-end gap-4">
          <Field label="Profilo di export">
            <select className="select" value={profile.id} onChange={(e) => setProfileId(Number(e.target.value))}>
              {profiles.data!.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
          {(["flac", "mp3"] as Destination[]).map((d) => (
            <label key={d} className="flex items-center gap-2 pb-1.5 text-sm font-medium">
              <input
                type="checkbox"
                checked={!!dests?.[d]}
                onChange={(e) => {
                  setDests({ ...(dests as Record<Destination, boolean>), [d]: e.target.checked });
                  invalidate();
                }}
              />
              {d.toUpperCase()}
            </label>
          ))}
          <Link to="/settings" className="link pb-1.5 text-sm">
            Modifica profili
          </Link>
        </div>
        <div>
          <div className="mb-1 flex items-center gap-3 text-sm">
            <span className="font-medium">
              Album ({sel.size}/{allIds.length})
            </span>
            <button className="link" onClick={() => (setSelected(new Set(allIds)), invalidate())}>
              Tutti
            </button>
            <button className="link" onClick={() => (setSelected(new Set()), invalidate())}>
              Nessuno
            </button>
          </div>
          <ul className="max-h-64 divide-y divide-zinc-100 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800" data-testid="album-select">
            {(albums.data ?? []).map((a) => (
              <li key={a.id}>
                <label className="flex cursor-pointer items-center gap-3 px-3 py-1.5 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/50">
                  <input type="checkbox" checked={sel.has(a.id)} onChange={() => toggleAlbum(a.id)} />
                  <span className="min-w-0 flex-1 truncate">
                    <span className="font-medium">{a.name ?? a.folder_name}</span> <span className="text-zinc-500 dark:text-zinc-400">— {a.artist ?? "?"}</span>
                  </span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">{plural(a.track_count, "traccia", "tracce")}</span>
                  {a.check_count > 0 && (
                    <Badge tone="warn" title={a.check_warnings.map((w) => w.message).join("\n")}>
                      <AlertTriangle size={12} aria-hidden />
                      {plural(a.check_count, "avviso", "avvisi")}
                    </Badge>
                  )}
                </label>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <Button variant="primary" disabled={!canPreview} onClick={() => preview.mutate(undefined)}>
            {preview.isPending ? "Calcolo…" : "Calcola anteprima"}
          </Button>
        </div>
      </div>

      {plan && (
        <div className="card space-y-3 p-4" data-testid="plan">
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <span>
              <strong>{plan.item_count}</strong> file da scrivere
            </span>
            {plan.error_count > 0 ? (
              <span className="font-medium text-red-700 dark:text-red-400" data-testid="plan-errors">
                {plan.error_count} errori bloccanti
              </span>
            ) : (
              <span className="text-green-700 dark:text-green-400">Nessun errore</span>
            )}
            {plan.existing_count > 0 && <Badge>{plan.existing_count} già esistenti</Badge>}
          </div>
          <ul className="space-y-0.5 text-sm" data-testid="plan-bases">
            {plan.destinations.map((d) => (
              <li key={d}>
                <span className="mr-2 rounded bg-zinc-200 px-1 text-xs uppercase dark:bg-zinc-700">{d}</span>
                <span className="text-zinc-500 dark:text-zinc-400">Cartella base:</span> <code className="break-all">{plan.bases[d] ?? "—"}</code>
              </li>
            ))}
          </ul>
          {plan.splits.length > 0 && (
            <div
              className="space-y-2 rounded-md border border-amber-400 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-950/30"
              data-testid="plan-splits"
            >
              <p className="flex items-center gap-1 font-semibold text-amber-800 dark:text-amber-300">
                <AlertTriangle size={16} aria-hidden /> {plan.splits.length === 1 ? "Un album verrebbe scritto" : `${plan.splits.length} album verrebbero scritti`} in più cartelle
              </p>
              {plan.splits.map((sp) => (
                <div key={`${sp.album_id}-${sp.destination}`} className="space-y-1">
                  <div>
                    <strong>{sp.album_name}</strong> <Badge>{sp.destination.toUpperCase()}</Badge>
                  </div>
                  <ul className="list-disc pl-5">
                    {sp.folders.map((f) => (
                      <li key={f.folder}>
                        <code>{f.folder || "(radice)"}</code> — {plural(f.count, "traccia", "tracce")}{f.main ? "" : " (anomala)"}
                      </li>
                    ))}
                  </ul>
                  <div className="text-xs text-zinc-600 dark:text-zinc-400">
                    Tracce responsabili: {sp.culprits.map((c) => `${c.title || c.src_rel}`).join(", ")}
                  </div>
                  <div className="text-xs">
                    Suggerimento: imposta ALBUMARTIST sull'album.{" "}
                    {sp.fixable ? (
                      <Button size="sm" disabled={fix.isPending} onClick={() => fix.mutate(sp.album_id)}>
                        Imposta ALBUMARTIST su tutto l'album
                      </Button>
                    ) : (
                      <span className="text-zinc-500 dark:text-zinc-400">(correzione automatica non disponibile con questo template: modifica i tag a mano)</span>
                    )}
                  </div>
                </div>
              ))}
              <p className="text-xs text-zinc-500 dark:text-zinc-400">Avviso non bloccante: puoi esportare comunque.</p>
            </div>
          )}
          {plan.errors.map((e) => (
            <p key={e} className="flex items-center gap-1 text-sm text-red-700 dark:text-red-400">
              <X size={14} aria-hidden className="shrink-0" /> {e}
            </p>
          ))}
          {plan.warnings.length > 0 && (
            <ul className="space-y-0.5 text-sm text-amber-700 dark:text-amber-400" data-testid="plan-warnings">
              {plan.warnings.map((w) => (
                <li key={w} className="flex items-center gap-1">
                  <AlertTriangle size={14} aria-hidden className="shrink-0" /> {w}
                </li>
              ))}
            </ul>
          )}
          <PlanTable
            plan={plan}
            albumNames={plan.albums}
            onForce={(id, on) => (on ? setForceAsk(id) : setForce(id, false))}
          />
          <PreviousSection plan={plan} del={delPrev} setDel={setDelPrev} excluded={excluded} setExcluded={setExcluded} md5In={md5In} setMd5In={setMd5In} />
          {plan.existing_count > 0 && (
            <fieldset className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-800 dark:bg-amber-950/30">
              <legend className="px-1 font-medium">{plural(plan.existing_count, "file esiste già", "file esistono già")} a destinazione</legend>
              <label className="mr-6 inline-flex items-center gap-2">
                <input type="radio" name="conflict" checked={conflict === "skip"} onChange={() => setConflict("skip")} /> Salta i file esistenti
              </label>
              <label className="inline-flex items-center gap-2">
                <input type="radio" name="conflict" checked={conflict === "overwrite"} onChange={() => setConflict("overwrite")} /> Sovrascrivi
              </label>
              <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">Per rinunciare basta non avviare l'export.</p>
            </fieldset>
          )}
          <div>
            <Button variant="primary" icon={Play} disabled={!canStart} onClick={() => (conflict === "overwrite" ? setConfirmOverwrite(true) : start.mutate())}>
              {start.isPending ? "Avvio…" : "Avvia export"}
            </Button>
            {!plan.ok && <span className="ml-3 text-sm text-red-700 dark:text-red-400">Correggi gli errori per esportare.</span>}
          </div>
        </div>
      )}
      <ConfirmDialog
        open={forceAsk !== null}
        title="Esportare un file corrotto?"
        message="Il controllo di integrità (flac -t) ha rilevato errori in questo file sorgente. L'export copierà l'audio così com'è: la copia avrà gli stessi difetti (salti, rumori o brani troncati) e l'MP3 verrà codificato da un audio danneggiato. La forzatura resterà registrata nel report; la verifica post-export confronterà il risultato con la sorgente corrotta."
        confirmLabel="Forza l'export"
        danger
        onConfirm={() => {
          if (forceAsk !== null) setForce(forceAsk, true);
          setForceAsk(null);
        }}
        onCancel={() => setForceAsk(null)}
      />
      <ConfirmDialog
        open={confirmOverwrite}
        title="Sovrascrivere i file esistenti?"
        message={`${plural(plan?.existing_count ?? 0, "file a destinazione verrà sostituito", "file a destinazione verranno sostituiti")}.`}
        confirmLabel="Sovrascrivi ed esporta"
        danger
        onConfirm={() => {
          setConfirmOverwrite(false);
          start.mutate();
        }}
        onCancel={() => setConfirmOverwrite(false)}
      />
    </div>
  );
}

// ------------------------------------------------------------------ run view

function AlbumRow({ a }: { a: RunAlbum }) {
  return (
    <li className="space-y-0.5 py-1.5">
      <div className="flex items-center gap-2 text-sm">
        <span className="min-w-0 flex-1 truncate">{a.name || "(album)"}</span>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">
          {a.done}/{a.total}
        </span>
        {a.verify_failed > 0 && <Badge tone="error">{plural(a.verify_failed, "verifica fallita", "verifiche fallite")}</Badge>}
        {a.error > 0 && <Badge tone="error">{plural(a.error, "errore", "errori")}</Badge>}
      </div>
      <Bar done={a.done} total={a.total} tone={a.error || a.verify_failed ? "red" : "indigo"} />
    </li>
  );
}

function RunView({ runId, onNew }: { runId: number; onNew: () => void }) {
  const qc = useQueryClient();
  const run = useQuery({
    queryKey: ["export-run", runId],
    queryFn: () => api.exportRun(runId),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });
  const [cleanupOpen, setCleanupOpen] = useState(false);
  const [report, setReport] = useState<CleanupReport | null>(null);
  const cancel = useMutation({
    mutationFn: () => api.cancelExport(runId),
    onSuccess: () => setConfirmStop(false),
    onError: (e) => {
      setConfirmStop(false);
      toast(errMsg(e), "error");
    },
  });
  const [showErrors, setShowErrors] = useState(true);
  const [confirmStop, setConfirmStop] = useState(false);
  const r = run.data;
  if (!r)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  const t = r.totals;
  const running = r.status === "running";
  const cleaned = r.cleanup ?? report;
  return (
    <div className="space-y-4" data-testid="run-view" data-status={r.status}>
      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            {r.status === "done" && t.error === 0 && t.verify_failed === 0 && <Check size={18} aria-hidden className="text-green-700 dark:text-green-400" />}
            Export «{r.profile_name}» — {STATUS_LABEL[r.status] ?? r.status}
          </h2>
          <span className="text-sm text-zinc-500 dark:text-zinc-400">{r.destinations.map((d) => d.toUpperCase()).join(" + ")}</span>
          {running && (
            <Button variant="danger-ghost" icon={Square} className="ml-auto" onClick={() => setConfirmStop(true)} disabled={cancel.isPending}>
              Interrompi export…
            </Button>
          )}
          {!running && (
            <Button className="ml-auto" onClick={onNew}>
              Nuovo export
            </Button>
          )}
        </div>
        <Bar done={t.done} total={t.total} tone={t.error || t.verify_failed ? "amber" : "indigo"} />
        <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm" data-testid="run-counts">
          <span>
            {t.done}/{t.total} file {running && fmtEta(r.eta_seconds)}
          </span>
          <span className="text-green-700 dark:text-green-400" data-testid="count-verified">
            {t.verified} verificati
          </span>
          {t.written > 0 && <span data-testid="count-written">{t.written} scritti (non verificati)</span>}
          {(t.verify_failed > 0 || t.verified > 0) && (
            <span className={t.verify_failed ? "font-medium text-red-700 dark:text-red-400" : ""} data-testid="count-verify-failed">
              {t.verify_failed} verifiche fallite
            </span>
          )}
          <span>{t.skipped} saltati</span>
          <span className={t.error ? "font-medium text-red-700 dark:text-red-400" : ""}>{plural(t.error, "errore", "errori")}</span>
          {t.cancelled > 0 && <span className="text-amber-700 dark:text-amber-400">{plural(t.cancelled, "interrotto", "interrotti")}</span>}
        </div>
        {r.error && <Alert tone="error">{r.error}</Alert>}
        {running && r.rg_progress?.active && r.rg_progress.total > 0 && (
          <p className="text-sm text-indigo-700 dark:text-indigo-300" data-testid="rg-stage">
            <Badge tone="accent" className="mr-1">ReplayGain</Badge>
            calcolo della loudness: {r.rg_progress.done}/{r.rg_progress.total}
          </p>
        )}
        {running && r.current.length > 0 && (
          <ul className="space-y-0.5 font-mono text-xs text-zinc-500 dark:text-zinc-400" data-testid="current-files">
            {r.current.slice(0, 6).map((c) => (
              <li key={`${c.destination}${c.path}`} className="truncate">
                <span className="mr-1 uppercase">{c.destination}</span>
                {c.stage === "verify" && <Badge tone="info" className="mr-1">verifica</Badge>}
                {c.path}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card p-4">
        <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">Album</h3>
        <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {r.albums.map((a) => (
            <AlbumRow key={a.album_id ?? a.name} a={a} />
          ))}
        </ul>
      </div>

      {(r.errors?.length ?? 0) > 0 && (
        <div className="card space-y-2 p-4" data-testid="run-errors">
          <button className="flex items-center gap-1 text-left text-sm font-semibold text-red-700 dark:text-red-400" onClick={() => setShowErrors(!showErrors)} aria-expanded={showErrors}>
            {showErrors ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} Errori e verifiche fallite ({t.error + t.verify_failed})
          </button>
          {showErrors && (
            <ul className="space-y-1 text-xs">
              {r.errors!.map((e) => (
                <li key={e.id} className="rounded bg-red-50 p-2 dark:bg-red-950/30">
                  <div className="font-mono">
                    <span className="mr-1 uppercase">{e.destination}</span>
                    {e.path || e.src_rel}
                    {e.status === "verify_failed" && <Badge tone="error" className="ml-2">verifica fallita</Badge>}
                  </div>
                  <div className="text-red-700 dark:text-red-400">{e.message}</div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {r.replaygain && r.replaygain.albums.length > 0 && <ReplayGainCard rep={r.replaygain} />}

      {r.previous && r.previous.items.length > 0 && <PreviousReportCard rep={r.previous} />}

      {(r.forced?.length ?? 0) > 0 && (
        <div className="card space-y-2 p-4" data-testid="run-forced">
          <h3 className="text-sm font-semibold text-amber-700 dark:text-amber-400">Tracce corrotte esportate su richiesta ({r.forced!.length})</h3>
          <ul className="space-y-1 text-xs">
            {r.forced!.map((e) => (
              <li key={e.id} className="rounded bg-amber-50 p-2 dark:bg-amber-950/30">
                <div className="font-mono">
                  <span className="mr-1 uppercase">{e.destination}</span>
                  {e.path || e.src_rel} <span className="font-sans text-zinc-500 dark:text-zinc-400">({e.status === "verified" ? "verificato" : e.status === "verify_failed" ? "verifica fallita" : e.status})</span>
                </div>
                {e.message && <div className="text-amber-800 dark:text-amber-300">{e.message}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {!running && (
        <div className="card flex flex-wrap items-center gap-3 p-4">
          {cleaned ? (
            <p className="text-sm" data-testid="cleanup-done">
              Pulizia eseguita ({cleaned.mode === "keep" ? "file sorgente lasciati" : `${plural(cleaned.deleted.length, "elemento eliminato", "elementi eliminati")}`}
              {cleaned.left.length > 0 ? `, ${cleaned.left.length} file audio non esportati rimasti` : ""}
              {cleaned.errors.length > 0 ? `, ${cleaned.errors.length} errori: ${cleaned.errors.join("; ")}` : ""}).
            </p>
          ) : t.written + t.verified + t.skipped > 0 ? (
            <>
              <Button variant="primary" onClick={() => setCleanupOpen(true)}>
                Pulisci workspace…
              </Button>
              <span className="text-sm text-zinc-500 dark:text-zinc-400">Solo gli album esportati con successo vengono presi in considerazione.</span>
            </>
          ) : (
            <span className="text-sm text-zinc-500 dark:text-zinc-400">Nessun file esportato: niente da pulire.</span>
          )}
        </div>
      )}
      <ConfirmDialog
        open={confirmStop}
        title="Interrompere l'export?"
        message="I file già scritti restano nella cartella di destinazione (non vengono eliminati) e il report indicherà quali tracce sono state interrotte. Per completare l'export dovrai avviarne uno nuovo: i file esistenti si possono saltare."
        confirmLabel="Interrompi export"
        cancelLabel="Continua l'export"
        danger
        busy={cancel.isPending}
        onConfirm={() => cancel.mutate()}
        onCancel={() => setConfirmStop(false)}
      />
      <CleanupDialog
        runId={runId}
        open={cleanupOpen}
        onClose={() => setCleanupOpen(false)}
        onDone={(rep) => {
          setCleanupOpen(false);
          setReport(rep);
          toast(rep.workspace_closed ? "Pulizia eseguita: workspace chiuso" : "Pulizia eseguita");
          void qc.invalidateQueries({ queryKey: ["export-run", runId] });
        }}
      />
    </div>
  );
}

export function ExportPage() {
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: ws.data?.status === "loaded" });
  const [runId, setRunId] = useState<number | null>(null);
  const [dismissed, setDismissed] = useState<number | null>(null);
  if (ws.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  if (ws.data?.status !== "loaded") {
    return (
      <div className="card mx-auto max-w-xl p-8 text-center">
        <h1 className="text-xl font-semibold">Export</h1>
        <p className="mt-2 text-sm text-zinc-500 dark:text-zinc-400">
          Nessun workspace caricato. <Link to="/" className="link">Apri una cartella</Link> per esportare.
        </p>
      </div>
    );
  }
  const latest = runs.data?.[0];
  const shown = runId ?? (latest && latest.id !== dismissed ? latest.id : null);
  return (
    <div className="space-y-4">
      <PageHeader title="Export" subtitle="Scrivi gli album del workspace nelle cartelle di destinazione, poi pulisci il workspace." />
      {shown !== null ? (
        <RunView
          runId={shown}
          onNew={() => {
            setDismissed(shown);
            setRunId(null);
          }}
        />
      ) : (
        <Setup onStarted={setRunId} />
      )}
    </div>
  );
}

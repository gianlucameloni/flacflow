import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, Check, ChevronDown, ChevronRight, ExternalLink, FolderSync, Play, Square, X } from "lucide-react";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, destLabel, type Destination } from "../api/types";
import type { AlbumSummary, CleanupReport, ExportPlan, PlanItem, PreviousExport, PreviousReport, ReplayGainReport, RunAlbum } from "../api/types";
import { AnalysisBadge } from "../components/AnalysisBadge";
import { CleanupDialog } from "../components/CleanupDialog";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { ExportedBadges } from "../components/ExportedBadges";
import { CleanupReportView } from "../components/CleanupReportView";
import { HistoryPanel } from "../components/HistoryPanel";
import { IntegrityBadge } from "../components/IntegrityBadge";
import { STOP_EXPORT_MESSAGE, fmtEta } from "../components/JobsBar";
import { PipelineDialog } from "../components/PipelineDialog";
import { toast } from "../components/Toast";
import { albumWarningItems } from "../components/WarningChips";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Field } from "../components/ui/Field";
import { PageHeader } from "../components/ui/PageHeader";
import { Progress } from "../components/ui/Progress";
import { Section } from "../components/ui/Section";
import { Spinner } from "../components/ui/Spinner";
import { Segmented, TabPanel } from "../components/ui/Tabs";
import { HISTORY_EVENT, toastUndoable } from "../hooks/useHistory";
import { usePersistentState } from "../hooks/usePersistentState";
import { albumTitle, fmtDateTime, plural } from "../lib";
import { type ErrorGroup, groupPlanErrors, splitTechnical } from "./planErrors";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

const STATUS_LABEL: Record<string, string> = {
  running: "In corso",
  done: "Completato",
  cancelled: "Interrotto",
  error: "Errore",
  interrupted: "Interrotto",
};

/** FLAC / MP3 / Opus / AAC of the plan or run on screen (the third destination depends on the codec). */
const DestLabelCtx = createContext<Partial<Record<Destination, string>>>({});
const useDestLabel = () => {
  const labels = useContext(DestLabelCtx);
  return (d: Destination) => destLabel(d, labels);
};

const DestChips = ({ dests }: { dests: Destination[] }) => {
  const label = useDestLabel();
  return (
    <>
      {dests.map((d) => (
        <Badge key={d}>{label(d)}</Badge>
      ))}
    </>
  );
};

/** A plan message; the technical part (raw flac text) goes into <details>. */
function PlanMessage({ msg, tone }: { msg: string; tone: "error" | "warn" }) {
  const { summary, detail } = tone === "error" ? splitTechnical(msg) : { summary: msg, detail: null };
  const Icon = tone === "error" ? X : AlertTriangle;
  return (
    <div className={`font-sans ${tone === "error" ? "text-red-700 dark:text-red-400" : "text-amber-700 dark:text-amber-400"}`}>
      <div className="flex items-start gap-1">
        <Icon size={12} aria-hidden className="mt-0.5 shrink-0" /> <span>{summary}</span>
      </div>
      {detail && (
        <details className="ml-4 text-zinc-600 dark:text-zinc-400">
          <summary className="cursor-pointer text-xs">Dettaglio tecnico</summary>
          <code className="break-all text-xs">{detail}</code>
        </details>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ plan: grouped errors

function ErrorGroups({
  groups,
  albums,
  onRunPipeline,
  onForce,
  onShowRows,
}: {
  groups: ErrorGroup[];
  albums: AlbumSummary[];
  onRunPipeline: (albumId: number) => void;
  onForce: (trackIds: number[]) => void;
  onShowRows: () => void;
}) {
  const byAlbum = new Map<number, ErrorGroup[]>();
  for (const g of groups) byAlbum.set(g.albumId, [...(byAlbum.get(g.albumId) ?? []), g]);
  return (
    <div className="space-y-2" data-testid="plan-error-groups">
      {[...byAlbum.entries()].map(([albumId, gs]) => (
        <div key={albumId} className="space-y-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm dark:border-red-800 dark:bg-red-950/30" data-testid="error-album">
          <div className="flex flex-wrap items-center gap-2">
            <strong>{gs[0]?.albumName}</strong>
            <Badge tone="error">{plural(gs.length, "problema", "problemi")}</Badge>
            <span className="ml-auto flex flex-wrap items-center gap-2">
              <Link to="/album/$albumId" params={{ albumId: String(albumId) }} className="btn btn-sm" data-testid="open-album">
                <ExternalLink size={14} aria-hidden /> Apri album
              </Link>
              {(() => {
                const a = albums.find((x) => x.id === albumId);
                const sug = a && a.provider_id === null ? a.suggested_provider_name : null;
                return (
                  <Button
                    size="sm"
                    icon={Play}
                    data-testid="run-pipeline-album"
                    title={sug ? `Assegna il provider suggerito (${sug}) ed esegui la sua pipeline sull'album` : undefined}
                    onClick={() => onRunPipeline(albumId)}
                  >
                    {sug ? `Assegna ${sug} ed esegui pipeline…` : "Esegui pipeline…"}
                  </Button>
                );
              })()}
            </span>
          </div>
          <ul className="space-y-2">
            {gs.map((g) => (
              <li key={g.key} className="space-y-0.5" data-testid="error-group">
                <div className="flex flex-wrap items-center gap-2">
                  <X size={14} aria-hidden className="shrink-0 text-red-700 dark:text-red-400" />
                  <span className="font-medium text-red-800 dark:text-red-300">
                    {g.albumName}: {g.title}
                  </span>
                  <DestChips dests={g.destinations} />
                  {g.forceable.length > 0 && (
                    <Button size="sm" variant="danger-ghost" data-testid="force-group" onClick={() => onForce(g.forceable)}>
                      Forza…
                    </Button>
                  )}
                </div>
                {g.cause && <p className="ml-5 text-xs text-zinc-600 dark:text-zinc-400">Causa probabile: {g.cause}</p>}
                {g.kind !== "missing-tag" && g.messages[0] && g.messages[0] !== g.title && (
                  <div className="ml-5 text-xs">
                    <PlanMessage msg={g.messages[0]} tone="error" />
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <button className="link text-xs" onClick={onShowRows}>
        Mostra le righe nel dettaglio dei file
      </button>
    </div>
  );
}

// ------------------------------------------------------------------ plan: split warnings (one block per album)

function SplitWarnings({ plan, fix }: { plan: ExportPlan; fix: { pending: boolean; run: (albumId: number) => void } }) {
  const byAlbum = new Map<number, typeof plan.splits>();
  for (const sp of plan.splits) byAlbum.set(sp.album_id, [...(byAlbum.get(sp.album_id) ?? []), sp]);
  return (
    <>
      {[...byAlbum.entries()].map(([albumId, sps]) => {
        const first = sps[0]!;
        const same = sps.every((s) => JSON.stringify(s.folders) === JSON.stringify(first.folders));
        const folderList = (sp: (typeof sps)[number]) => (
          <ul className="list-disc pl-5">
            {sp.folders.map((f) => (
              <li key={f.folder}>
                <code>{f.folder || "(radice)"}</code> — {plural(f.count, "traccia", "tracce")}
                {f.main ? "" : " (anomala)"}
              </li>
            ))}
          </ul>
        );
        return (
          <div key={albumId} className="space-y-1 text-sm" data-testid="plan-split">
            <div className="flex flex-wrap items-center gap-2">
              <AlertTriangle size={14} aria-hidden className="shrink-0 text-amber-700 dark:text-amber-400" />
              <strong>{first.album_name}</strong> verrebbe scritto in più cartelle
              <DestChips dests={sps.map((s) => s.destination)} />
            </div>
            {same
              ? folderList(first)
              : sps.map((sp) => (
                  <div key={sp.destination}>
                    <DestChips dests={[sp.destination]} />
                    {folderList(sp)}
                  </div>
                ))}
            <div className="text-xs text-zinc-600 dark:text-zinc-400">
              Tracce responsabili: {first.culprits.map((c) => `${c.title || c.src_rel}`).join(", ")}
            </div>
            <div className="text-xs">
              Suggerimento: imposta ALBUMARTIST sull'album.{" "}
              {first.fixable ? (
                <Button size="sm" disabled={fix.pending} onClick={() => fix.run(albumId)}>
                  Imposta ALBUMARTIST su tutto l'album
                </Button>
              ) : (
                <span className="text-zinc-500 dark:text-zinc-400">(correzione automatica non disponibile con questo template: modifica i tag a mano)</span>
              )}
            </div>
          </div>
        );
      })}
    </>
  );
}

// ------------------------------------------------------------------ plan: extra files and manifest (one block per album)

function ExtrasSummary({ plan }: { plan: ExportPlan }) {
  const label = useDestLabel();
  const extras = plan.extras ?? [];
  const manifests = plan.manifests ?? [];
  const playlists = plan.playlists ?? [];
  if (extras.length === 0 && manifests.length === 0 && playlists.length === 0) return null;
  const ids = [...new Set([...extras, ...manifests, ...playlists].map((x) => x.album_id))];
  const parts = [
    extras.length > 0 && plural(extras.length, "file extra", "file extra"),
    manifests.length > 0 && `${plural(manifests.length, "manifest", "manifest")} (flacflow.json)`,
    playlists.length > 0 && plural(playlists.length, "playlist", "playlist"),
  ].filter(Boolean);
  return (
    <div className="space-y-1 text-sm" data-testid="plan-extras">
      <div className="font-medium">File extra, manifest e playlist: {parts.join(", ")}</div>
      <ul className="space-y-0.5">
        {ids.map((id) => {
          const ex = extras.filter((x) => x.album_id === id);
          const mf = manifests.filter((x) => x.album_id === id);
          const pl = playlists.filter((x) => x.album_id === id);
          return (
            <li key={id} data-testid="plan-extras-album">
              <details>
                <summary className="cursor-pointer">
                  <span className="font-medium">{plan.albums[String(id)] ?? "Album"}</span>{" "}
                  <span className="text-zinc-500 dark:text-zinc-400">
                    {[ex.length > 0 && plural(ex.length, "file extra", "file extra"), mf.length > 0 && "manifest", pl.length > 0 && plural(pl.length, "playlist", "playlist")]
                      .filter(Boolean)
                      .join(" + ")}
                  </span>
                </summary>
                <ul className="ml-5 list-disc font-mono text-xs">
                  {[...ex, ...mf, ...pl].map((x, i) => (
                    <li key={`${x.path}-${i}`} className={x.errors.length ? "text-red-700 dark:text-red-400" : ""}>
                      <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">{label(x.destination)}</span>
                      {x.path || "(nessun percorso)"}
                      {x.exists && " (esiste)"}
                      {x.errors.map((e) => (
                        <span key={e} className="ml-2 font-sans">
                          {e}
                        </span>
                      ))}
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ plan: possible repeated purchases (13.10)

function DuplicateWarnings({ plan }: { plan: ExportPlan }) {
  const dups = plan.duplicates ?? [];
  if (dups.length === 0) return null;
  return (
    <ul className="space-y-1 text-sm text-amber-700 dark:text-amber-400" data-testid="plan-duplicates">
      {dups.map((d) => (
        <li key={`${d.album_id}-${d.folder}`} data-testid="plan-duplicate">
          <details>
            <summary className="cursor-pointer">
              <AlertTriangle size={14} aria-hidden className="mr-1 inline" />
              {d.warning}
            </summary>
            <div className="ml-5 mt-1 space-y-0.5 text-xs text-zinc-700 dark:text-zinc-300">
              <div>
                Album nel workspace: <strong>{d.album_name}</strong> ({d.tracks}/{d.total} tracce con lo stesso audio).
              </div>
              <div>
                Sorgente precedente: <code className="break-all">{d.folder || "(radice)"}</code>
                {d.at && ` · esportato il ${fmtDateTime(d.at)}`}
              </div>
              <ul className="list-disc font-mono">
                {d.files.map((f) => (
                  <li key={f.path} className="break-all">
                    <span className="mr-1 font-sans">{f.label}</span>
                    {f.path} <span className="font-sans text-zinc-500 dark:text-zinc-400">({f.status})</span>
                  </li>
                ))}
              </ul>
              {d.files_total > d.files.length && <div>… e altri {d.files_total - d.files.length} file.</div>}
            </div>
          </details>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ plan: detailed rows

function PlanTable({
  plan,
  albumNames,
  onForce,
  initialFilter,
}: {
  plan: ExportPlan;
  albumNames: Record<string, string>;
  onForce: (trackId: number, on: boolean) => void;
  initialFilter: "all" | "errors" | "existing";
}) {
  const [filter, setFilter] = useState<"all" | "errors" | "existing">(initialFilter);
  const [dest, setDest] = useState<"all" | Destination>("all");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(300);
  useEffect(() => setFilter(initialFilter), [initialFilter]);
  // once the blocking errors are gone (e.g. every corrupt track forced) the "errors" view is empty
  useEffect(() => {
    if (plan.error_count === 0) setFilter((f) => (f === "errors" ? "all" : f));
  }, [plan.error_count]);
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const items = plan.items.map((i) => ({ ...i, kind: "track" as const, shared: false }));
    const aux = <K extends "cover" | "extra" | "manifest" | "playlist">(
      kind: K,
      list: { album_id: number; destination: Destination; path: string; errors: string[]; exists: boolean; src_rel?: string; shared?: boolean }[],
      label: string,
    ) =>
      list.map((c) => ({
        track_id: -1,
        album_id: c.album_id,
        destination: c.destination,
        src_rel: c.src_rel ?? label,
        path: c.path,
        errors: c.errors,
        warnings: [] as string[],
        exists: c.exists,
        integrity: "ok" as PlanItem["integrity"],
        forced: false,
        kind,
        shared: c.shared ?? false,
      }));
    const covers = aux("cover", plan.covers, "(copertina)");
    const extras = aux("extra", plan.extras ?? [], "(extra)");
    const manifests = aux("manifest", plan.manifests ?? [], "(manifest)");
    const playlists = aux("playlist", plan.playlists ?? [], "(playlist)");
    return [...items, ...covers, ...extras, ...manifests, ...playlists].filter(
      (r) =>
        (dest === "all" || r.destination === dest) &&
        (filter === "all" || (filter === "errors" ? r.errors.length > 0 : r.exists)) &&
        (!needle || r.path.toLowerCase().includes(needle) || r.src_rel.toLowerCase().includes(needle)),
    );
  }, [plan, filter, dest, q]);
  const shown = rows.slice(0, limit);
  const label = useDestLabel();
  const dests = DESTINATIONS.filter((d) => plan.destinations.includes(d));
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <Segmented
          size="sm"
          label="Filtro righe"
          value={filter}
          onChange={setFilter}
          items={[
            { value: "all", label: `Tutti (${plan.item_count + (plan.extras?.length ?? 0) + (plan.manifests?.length ?? 0) + (plan.playlists?.length ?? 0)})` },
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
              { value: "all" as const, label: dests.map(label).join(" + ") },
              ...dests.map((d) => ({ value: d, label: label(d) })),
            ]}
          />
        )}
        <input className="input w-56" placeholder="Filtra…" aria-label="Filtra le righe" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card max-h-[28rem] overflow-auto" data-testid="plan-table">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 z-10 bg-zinc-100 dark:bg-zinc-800">
            <tr>
              <th className="px-2 py-1">Sorgente</th>
              <th className="px-2 py-1">Destinazione (percorso relativo)</th>
              <th className="px-2 py-1" />
              <th className="px-2 py-1" />
            </tr>
          </thead>
          {dests.map((d) => {
            const list = shown.filter((r) => r.destination === d);
            if (list.length === 0) return null;
            return (
              <tbody key={d}>
                <tr className="bg-zinc-50 dark:bg-zinc-900">
                  <td colSpan={4} className="px-2 py-1">
                    <Badge>{label(d)}</Badge> <span className="text-zinc-500 dark:text-zinc-400">Cartella base:</span>{" "}
                    <code className="break-all" data-testid="plan-base">
                      {(plan.bases[d] ?? "").replace(/\/+$/, "")}/
                    </code>
                  </td>
                </tr>
                {list.map((r, idx) => (
                  <tr key={`${r.destination}-${r.track_id}-${r.kind}-${idx}`} className={`border-t border-zinc-100 align-top dark:border-zinc-800 ${r.errors.length ? "bg-red-50 dark:bg-red-950/30" : ""}`} data-error={r.errors.length > 0}>
                    <td className="px-2 py-1 font-mono text-zinc-500 dark:text-zinc-400" title={albumNames[String(r.album_id)]}>
                      {r.src_rel}
                    </td>
                    <td className="px-2 py-1 font-mono">
                      {r.path ? <span data-testid="plan-path">{r.path}</span> : <em className="text-red-700 dark:text-red-400">(nessun percorso)</em>}
                      {r.errors.map((e) => (
                        <PlanMessage key={e} msg={e} tone="error" />
                      ))}
                      {r.warnings.map((e) => (
                        <PlanMessage key={e} msg={e} tone="warn" />
                      ))}
                    </td>
                    <td className="whitespace-nowrap px-2 py-1">
                      {r.exists && <Badge>esiste</Badge>}
                      {r.shared && (
                        <Badge title="Un'altra destinazione scrive già questo cover.jpg nella stessa cartella: viene scritto una sola volta.">condiviso</Badge>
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
              </tbody>
            );
          })}
          {rows.length === 0 && (
            <tbody>
              <tr>
                <td colSpan={4} className="px-2 py-4 text-center text-zinc-500 dark:text-zinc-400">
                  Nessuna riga.
                </td>
              </tr>
            </tbody>
          )}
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
  const label = useDestLabel();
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
                aria-label={`Elimina i vecchi ${label(d)} in percorsi diversi`}
              />
              Elimina i vecchi {label(d)} in percorsi diversi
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
                              {p.kind === "extra" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(extra)</span>}
                              {p.kind === "manifest" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(manifest)</span>}
                              {p.kind === "playlist" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(playlist)</span>}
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
  const dl = useDestLabel();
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
            <span className="mr-1 uppercase">{dl(i.destination)}</span>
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

// ------------------------------------------------------------------ section 1: profile and albums

function AlbumChoiceRow({ a, checked, onToggle }: { a: AlbumSummary; checked: boolean; onToggle: () => void }) {
  const warns = albumWarningItems(a);
  return (
    <li>
      <label className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/50" data-testid="export-album-row">
        <input type="checkbox" checked={checked} onChange={onToggle} />
        <span className="min-w-0 flex-1 basis-64 truncate">
          <span className="font-medium">{albumTitle(a)}</span> <span className="text-zinc-500 dark:text-zinc-400">— {a.artist ?? "?"}</span>
        </span>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">{plural(a.track_count, "traccia", "tracce")}</span>
        <span className="flex flex-wrap items-center gap-1">
          <IntegrityBadge integrity={a.integrity} />
          <AnalysisBadge analysis={a.analysis} />
          {a.provider_name ? (
            <Badge title="Provider assegnato">{a.provider_name}</Badge>
          ) : (
            <Badge tone="warn" title="Nessun provider assegnato: la pipeline non è stata eseguita su questo album" data-testid="no-provider">
              <AlertTriangle size={12} aria-hidden /> nessun provider
            </Badge>
          )}
          <ExportedBadges album={a} />
          {warns.length > 0 && (
            <Badge tone={warns.some((w) => w.tone === "error") ? "error" : "warn"} title={warns.map((w) => w.text).join("\n")}>
              <AlertTriangle size={12} aria-hidden />
              {plural(warns.length, "avviso", "avvisi")}
            </Badge>
          )}
        </span>
      </label>
    </li>
  );
}

/** «2 album senza provider · 1 traccia corrotta · 3 con avvisi» for the selected albums. */
function SelectionSummary({ albums }: { albums: AlbumSummary[] }) {
  const noProvider = albums.filter((a) => a.provider_id === null).length;
  const corrupt = albums.reduce((n, a) => n + a.integrity.corrupt, 0);
  const warned = albums.filter((a) => albumWarningItems(a).length > 0).length;
  const bits: { text: string; tone: "warn" | "error" }[] = [];
  if (noProvider > 0) bits.push({ text: plural(noProvider, "album senza provider", "album senza provider"), tone: "warn" });
  if (corrupt > 0) bits.push({ text: plural(corrupt, "traccia corrotta", "tracce corrotte"), tone: "error" });
  if (warned > 0) bits.push({ text: `${warned} con avvisi`, tone: "warn" });
  return (
    <p className="flex flex-wrap items-center gap-x-2 text-sm" data-testid="selection-summary">
      {bits.length === 0 ? (
        <span className="text-green-700 dark:text-green-400">
          <Check size={14} aria-hidden className="mr-1 inline" />
          Nessun problema rilevato negli album selezionati.
        </span>
      ) : (
        bits.map((b, i) => (
          <span key={b.text} className={b.tone === "error" ? "font-medium text-red-700 dark:text-red-400" : "text-amber-700 dark:text-amber-400"}>
            {i > 0 && <span className="mr-2 text-zinc-400">·</span>}
            {b.text}
          </span>
        ))
      )}
    </p>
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
  const [stale, setStale] = useState(false);
  const [conflict, setConflict] = useState<"skip" | "overwrite" | null>(null);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  // corrupt tracks the user chose to export anyway (sent as force_tracks)
  const [forced, setForced] = useState<Set<number>>(new Set());
  const [forceAsk, setForceAsk] = useState<number[] | null>(null);
  const [pipeAlbum, setPipeAlbum] = useState<number | null>(null);
  const [rowsOpen, setRowsOpen] = useState(false);
  // previous exports in other paths: delete switches (default off) and per-file opt-outs
  const [delPrev, setDelPrev] = useState<Record<Destination, boolean>>({ flac: false, mp3: false, opus: false });
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  // probable (md5) matches the user explicitly ticked: never pre-selected
  const [md5In, setMd5In] = useState<Set<string>>(new Set());
  // keys of the previous exports shown by the last plan (survives setPlan(null))
  const prevKeys = useRef<Set<string> | null>(null);

  const profile = profiles.data?.find((p) => p.id === profileId) ?? profiles.data?.[0];
  useEffect(() => {
    if (profile) setDests({ flac: profile.flac.enabled, mp3: profile.mp3.enabled, opus: profile.opus?.enabled ?? false });
    setPlan(null);
  }, [profile?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  // an undo / redo changes the tags the plan was computed from: drop it
  const planRef = useRef(plan);
  planRef.current = plan;
  useEffect(() => {
    const drop = () => {
      if (planRef.current) {
        setPlan(null);
        setStale(true);
      }
    };
    window.addEventListener(HISTORY_EVENT, drop);
    return () => window.removeEventListener(HISTORY_EVENT, drop);
  }, []);
  const allIds = useMemo(() => (albums.data ?? []).map((a) => a.id), [albums.data]);
  const sel = selected ?? new Set(allIds);
  const activeDests = DESTINATIONS.filter((d) => dests?.[d]);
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
      setStale(false);
      setConflict(null);
      // A new plan must never silently widen the deletion set: keep the choices that still map
      // onto the new list, and switch a destination off when files appeared that were not there.
      const keys = new Set<string>();
      const fresh: Record<Destination, boolean> = { flac: false, mp3: false, opus: false };
      for (const d of p.destinations)
        for (const x of p.previous_exports[d] ?? []) {
          const k = prevKey(x);
          keys.add(k);
          if (prevKeys.current === null || !prevKeys.current.has(k)) fresh[d] = true;
        }
      prevKeys.current = keys;
      setExcluded((s) => new Set([...s].filter((k) => keys.has(k))));
      setMd5In((s) => new Set([...s].filter((k) => keys.has(k))));
      setDelPrev((d) => ({ flac: d.flac && !fresh.flac, mp3: d.mp3 && !fresh.mp3, opus: d.opus && !fresh.opus }));
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const fix = useMutation({
    mutationFn: (albumId: number) => api.fixAlbumArtist(albumId),
    onSuccess: () => {
      toastUndoable(qc, "ALBUMARTIST impostato su tutto l'album", "ALBUMARTIST ripristinato");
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
          opus: delPrev.opus,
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
  if (!profile)
    return (
      <EmptyState title="Nessun profilo di export" action={<Link to="/settings" className="btn">Crea un profilo in Impostazioni</Link>}>
        Un profilo definisce cartelle di destinazione, template dei percorsi e codifica.
      </EmptyState>
    );
  const toggleAlbum = (id: number) => {
    const n = new Set(sel);
    if (n.has(id)) n.delete(id);
    else n.add(id);
    setSelected(n);
    invalidate();
  };
  const setForce = (trackIds: number[], on: boolean) => {
    const n = new Set(forced);
    for (const id of trackIds) {
      if (on) n.add(id);
      else n.delete(id);
    }
    setForced(n);
    preview.mutate(n); // the plan token depends on the forced set
  };
  const list = albums.data ?? [];
  /** «Esegui pipeline…» from the plan: an album without provider first gets the suggested one (otherwise only Common runs) */
  const runPipelineFor = async (albumId: number) => {
    const a = list.find((x) => x.id === albumId);
    if (a && a.provider_id === null && a.suggested_provider_id !== null) {
      try {
        await api.assignProvider({ album_ids: [albumId], provider_id: a.suggested_provider_id });
        await qc.invalidateQueries({ queryKey: ["albums"] });
      } catch (e) {
        toast(errMsg(e), "error");
        return;
      }
    }
    setPipeAlbum(albumId);
  };
  const selectedAlbums = list.filter((a) => sel.has(a.id));
  const canPreview = activeDests.length > 0 && sel.size > 0 && !preview.isPending;
  const canStart = plan && plan.ok && (plan.existing_count === 0 || conflict !== null) && !start.isPending;
  const groups = plan ? groupPlanErrors(plan, list) : [];
  const warnBlocks = plan ? new Set(plan.splits.map((s) => s.album_id)).size + plan.warnings.length : 0;

  return (
    <DestLabelCtx.Provider value={plan?.labels ?? { opus: destLabel("opus", undefined, profile.opus) }}>
    <div className="space-y-4">
      <Section step={1} title="Profilo e album" subtitle="Scegli il profilo di export, le destinazioni e gli album da scrivere." testId="export-step-1">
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
          {DESTINATIONS.map((d) => (
            <label key={d} className="flex items-center gap-2 pb-1.5 text-sm font-medium">
              <input
                type="checkbox"
                checked={!!dests?.[d]}
                onChange={(e) => {
                  setDests({ ...(dests as Record<Destination, boolean>), [d]: e.target.checked });
                  invalidate();
                }}
              />
              {destLabel(d, undefined, profile.opus)}
            </label>
          ))}
          <Link to="/settings" className="link pb-1.5 text-sm">
            Modifica profili
          </Link>
        </div>
        <div className="space-y-2">
          <div className="flex items-center gap-3 text-sm">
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
          <SelectionSummary albums={selectedAlbums} />
          <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800" data-testid="album-select">
            {list.map((a) => (
              <AlbumChoiceRow key={a.id} a={a} checked={sel.has(a.id)} onToggle={() => toggleAlbum(a.id)} />
            ))}
          </ul>
        </div>
      </Section>

      <Section
        step={2}
        title="Anteprima"
        subtitle="Calcola cosa verrebbe scritto: errori, file già presenti e avvisi."
        testId="export-step-2"
        actions={
          <Button variant={plan ? "secondary" : "primary"} disabled={!canPreview} onClick={() => preview.mutate(undefined)}>
            {preview.isPending ? "Calcolo…" : plan ? "Ricalcola anteprima" : "Calcola anteprima"}
          </Button>
        }
      >
        {stale && !plan && (
          <Alert tone="info">Hai annullato o ripetuto una modifica: l'anteprima non è più valida. Ricalcolala per continuare.</Alert>
        )}
        {!plan && !stale && <p className="text-sm text-zinc-500 dark:text-zinc-400">Nessuna anteprima: scegli gli album e premi «Calcola anteprima».</p>}
        {plan && (
          <div className="space-y-3" data-testid="plan">
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <span>
                <strong>{plan.item_count}</strong> file da scrivere
              </span>
              {plan.error_count > 0 ? (
                <span className="font-medium text-red-700 dark:text-red-400" data-testid="plan-errors">
                  {plan.error_count} errori bloccanti
                </span>
              ) : (
                <span className="text-green-700 dark:text-green-400">
                  <Check size={14} aria-hidden className="mr-1 inline" />
                  Nessun errore
                </span>
              )}
              {plan.existing_count > 0 && <Badge>{plan.existing_count} già esistenti</Badge>}
            </div>
            <ul className="space-y-0.5 text-sm" data-testid="plan-bases">
              {plan.destinations.map((d) => (
                <li key={d}>
                  <Badge className="mr-2">{destLabel(d, plan.labels)}</Badge>
                  <span className="text-zinc-500 dark:text-zinc-400">Cartella base:</span> <code className="break-all">{plan.bases[d] ?? "—"}</code>
                </li>
              ))}
            </ul>

            <ExtrasSummary plan={plan} />

            {/* 1. blocking errors */}
            {plan.errors.map((e) => (
              <Alert key={e} tone="error">
                {e}
              </Alert>
            ))}
            {groups.length > 0 && (
              <ErrorGroups groups={groups} albums={list} onRunPipeline={runPipelineFor} onForce={(ids) => setForceAsk(ids)} onShowRows={() => setRowsOpen(true)} />
            )}

            {/* 2. conflicts: existing files */}
            {plan.existing_count > 0 && (
              <fieldset className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-800 dark:bg-amber-950/30" data-testid="plan-conflicts">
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

            {/* 3. previous exports */}
            <PreviousSection plan={plan} del={delPrev} setDel={setDelPrev} excluded={excluded} setExcluded={setExcluded} md5In={md5In} setMd5In={setMd5In} />

            {/* 4. warnings (collapsible when there are more than two blocks) */}
            {warnBlocks > 0 && (
              <details className="rounded-md border border-amber-400 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-950/30" open={warnBlocks <= 2} data-testid="plan-splits">
                <summary className="cursor-pointer font-semibold text-amber-800 dark:text-amber-300">
                  <AlertTriangle size={16} aria-hidden className="mr-1 inline" />
                  {plural(warnBlocks, "avviso non bloccante", "avvisi non bloccanti")}
                </summary>
                <div className="mt-2 space-y-3">
                  <SplitWarnings plan={plan} fix={{ pending: fix.isPending, run: (id) => fix.mutate(id) }} />
                  <DuplicateWarnings plan={plan} />
                  {plan.warnings.filter((w) => !plan.duplicates?.some((d) => d.warning === w)).length > 0 && (
                    <ul className="space-y-0.5 text-sm text-amber-700 dark:text-amber-400" data-testid="plan-warnings">
                      {plan.warnings.filter((w) => !plan.duplicates?.some((d) => d.warning === w)).map((w) => (
                        <li key={w} className="flex items-center gap-1">
                          <AlertTriangle size={14} aria-hidden className="shrink-0" /> {w}
                        </li>
                      ))}
                    </ul>
                  )}
                  <p className="text-xs text-zinc-500 dark:text-zinc-400">Avvisi non bloccanti: puoi esportare comunque.</p>
                </div>
              </details>
            )}

            <details open={rowsOpen} onToggle={(e) => setRowsOpen((e.currentTarget as HTMLDetailsElement).open)} data-testid="plan-rows">
              <summary className="cursor-pointer text-sm font-medium">Dettaglio dei file ({plan.item_count})</summary>
              <div className="mt-2">
                <PlanTable
                  plan={plan}
                  albumNames={plan.albums}
                  onForce={(id, on) => (on ? setForceAsk([id]) : setForce([id], false))}
                  initialFilter={plan.error_count ? "errors" : "all"}
                />
              </div>
            </details>
          </div>
        )}
      </Section>

      <Section
        step={3}
        title="Esecuzione"
        subtitle="Scrittura e verifica dei file, con l'avanzamento in tempo reale."
        testId="export-step-3"
        actions={
          <Button variant="primary" icon={Play} disabled={!canStart} onClick={() => (conflict === "overwrite" ? setConfirmOverwrite(true) : start.mutate())}>
            {start.isPending ? "Avvio…" : "Avvia export"}
          </Button>
        }
        className={plan ? "" : "opacity-70"}
      >
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          {!plan
            ? "Calcola prima l'anteprima."
            : !plan.ok
              ? "Correggi gli errori bloccanti dell'anteprima per esportare."
              : plan.existing_count > 0 && conflict === null
                ? "Scegli cosa fare dei file già esistenti."
                : `Pronto: ${plural(plan.item_count, "file", "file")} verranno scritti.`}
        </p>
      </Section>
      <Section step={4} title="Pulizia" subtitle="Dopo l'export potrai rimuovere dal workspace gli album esportati." className="opacity-70" testId="export-step-4">
        <p className="text-sm text-zinc-500 dark:text-zinc-400">Disponibile a export concluso.</p>
      </Section>

      <PipelineDialog
        request={pipeAlbum !== null ? { album_ids: [pipeAlbum] } : null}
        title={`Esegui pipeline — ${list.find((a) => a.id === pipeAlbum)?.name ?? "album"}`}
        onClose={() => setPipeAlbum(null)}
        onApplied={() => {
          toast("Pipeline applicata: ricalcolo l'anteprima");
          preview.mutate(undefined);
        }}
      />
      <ConfirmDialog
        open={forceAsk !== null}
        title={forceAsk && forceAsk.length > 1 ? `Esportare ${forceAsk.length} file corrotti?` : "Esportare un file corrotto?"}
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
    </DestLabelCtx.Provider>
  );
}

// ------------------------------------------------------------------ run view

function AlbumRow({ a, ok }: { a: RunAlbum; ok: boolean }) {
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
      <Progress size="sm" done={a.done} total={a.total} tone={a.error || a.verify_failed ? "error" : ok && a.done >= a.total ? "ok" : "info"} />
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
    onSettled: () => setConfirmStop(false),
  });
  const [showErrors, setShowErrors] = useState(true);
  const [albumsOpen, setAlbumsOpen] = useState<boolean | null>(null);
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
  const problems = t.error > 0 || t.verify_failed > 0;
  const success = r.status === "done" && !problems;
  const exportedSomething = t.written + t.verified + t.skipped > 0;
  const albumsShown = albumsOpen ?? (running || problems || !success);
  const tone = problems || r.status === "cancelled" || r.status === "interrupted" ? "warn" : success ? "ok" : "info";
  const counters: { key: string; node: React.ReactNode }[] = [
    { key: "files", node: <span>{t.done}/{t.total} file {running && fmtEta(r.eta_seconds)}</span> },
  ];
  if (t.verified > 0 || running)
    counters.push({ key: "verified", node: <span className="text-green-700 dark:text-green-400" data-testid="count-verified">{t.verified} verificati</span> });
  if (t.written > 0) counters.push({ key: "written", node: <span data-testid="count-written">{t.written} scritti (non verificati)</span> });
  if (t.verify_failed > 0)
    counters.push({ key: "vf", node: <span className="font-medium text-red-700 dark:text-red-400" data-testid="count-verify-failed">{t.verify_failed} verifiche fallite</span> });
  const kinds = r.by_kind ?? {};
  const kindLabel: [string, string, string][] = [
    ["track", "traccia", "tracce"],
    ["cover", "copertina", "copertine"],
    ["extra", "file extra", "file extra"],
    ["manifest", "manifest", "manifest"],
  ];
  if ((kinds.extra?.total ?? 0) > 0 || (kinds.manifest?.total ?? 0) > 0)
    counters.push({
      key: "kinds",
      node: (
        <span data-testid="count-kinds">
          {kindLabel
            .filter(([k]) => (kinds[k]?.total ?? 0) > 0)
            .map(([k, one, many]) => plural(kinds[k]!.total!, one, many))
            .join(" · ")}
        </span>
      ),
    });
  if (t.skipped > 0) counters.push({ key: "skipped", node: <span>{t.skipped} saltati</span> });
  if (t.error > 0) counters.push({ key: "error", node: <span className="font-medium text-red-700 dark:text-red-400">{plural(t.error, "errore", "errori")}</span> });
  if (t.cancelled > 0) counters.push({ key: "cancelled", node: <span className="text-amber-700 dark:text-amber-400">{plural(t.cancelled, "interrotto", "interrotti")}</span> });

  return (
    <DestLabelCtx.Provider value={r.labels ?? {}}>
    <div className="space-y-4" data-testid="run-view" data-status={r.status}>
      {!running && (
        <div className="card flex flex-wrap items-center gap-3 p-4" data-testid="run-actions">
          {cleaned ? (
            <span className="flex items-center gap-1.5 text-sm font-medium text-green-700 dark:text-green-400">
              <Check size={16} aria-hidden /> Pulizia eseguita
            </span>
          ) : exportedSomething ? (
            <Button variant="primary" icon={FolderSync} onClick={() => setCleanupOpen(true)}>
              Pulisci workspace…
            </Button>
          ) : (
            <span className="text-sm text-zinc-500 dark:text-zinc-400">Nessun file esportato: niente da pulire.</span>
          )}
          <Link to="/compare" className="btn" data-testid="go-compare">
            Confronta con i riferimenti <ArrowRight size={16} aria-hidden />
          </Link>
          <Button className="ml-auto" onClick={onNew}>
            Nuovo export
          </Button>
        </div>
      )}

      <Section
        step={3}
        testId="export-step-3"
        title={
          <span className="flex items-center gap-2">
            {success && <Check size={18} aria-hidden className="text-green-700 dark:text-green-400" />}
            Esecuzione — «{r.profile_name}»: {STATUS_LABEL[r.status] ?? r.status}
          </span>
        }
        subtitle={r.destinations.map((d) => destLabel(d, r.labels)).join(" + ")}
        actions={
          running && (
            <Button variant="danger-ghost" icon={Square} onClick={() => setConfirmStop(true)} disabled={cancel.isPending}>
              Interrompi export…
            </Button>
          )
        }
      >
        <Progress done={t.done} total={t.total} tone={tone} />
        <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm" data-testid="run-counts">
          {counters.map((c) => (
            <span key={c.key}>{c.node}</span>
          ))}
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
                <span className="mr-1 uppercase">{destLabel(c.destination, r.labels)}</span>
                {c.stage === "verify" && <Badge tone="info" className="mr-1">verifica</Badge>}
                {c.path}
              </li>
            ))}
          </ul>
        )}
        <div>
          <button className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400" aria-expanded={albumsShown} onClick={() => setAlbumsOpen(!albumsShown)} data-testid="run-albums-toggle">
            {albumsShown ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} Album ({r.albums.length})
          </button>
          {albumsShown && (
            <ul className="mt-1 divide-y divide-zinc-100 dark:divide-zinc-800" data-testid="run-albums">
              {r.albums.map((a) => (
                <AlbumRow key={a.album_id ?? a.name} a={a} ok={success} />
              ))}
            </ul>
          )}
        </div>
      </Section>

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
                    <span className="mr-1 uppercase">{destLabel(e.destination, r.labels)}</span>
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
                  <span className="mr-1 uppercase">{destLabel(e.destination, r.labels)}</span>
                  {e.path || e.src_rel} <span className="font-sans text-zinc-500 dark:text-zinc-400">({e.status === "verified" ? "verificato" : e.status === "verify_failed" ? "verifica fallita" : e.status})</span>
                </div>
                {e.message && <div className="text-amber-800 dark:text-amber-300">{e.message}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}

      <Section step={4} title="Pulizia" subtitle="Rimuovi dal workspace gli album esportati, lasciando, archiviando o eliminando i file sorgente." testId="export-step-4" className={running ? "opacity-70" : ""}>
        {cleaned ? (
          <CleanupReportView report={cleaned} />
        ) : running ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">Disponibile a export concluso.</p>
        ) : exportedSomething ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">
            Usa «Pulisci workspace…» nella barra in alto. Solo gli album esportati con successo vengono presi in considerazione.
          </p>
        ) : (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">Nessun file esportato: niente da pulire.</p>
        )}
      </Section>

      <ConfirmDialog
        open={confirmStop}
        title="Interrompere l'export?"
        message={STOP_EXPORT_MESSAGE}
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
    </DestLabelCtx.Provider>
  );
}

function ExportFlow() {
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
      <EmptyState title="Nessun workspace caricato" action={<Link to="/" className="btn btn-primary">Apri una cartella</Link>}>
        Apri una cartella nel Workspace per esportarne gli album.
      </EmptyState>
    );
  }
  const latest = runs.data?.[0];
  const shown = runId ?? (latest && latest.id !== dismissed ? latest.id : null);
  return shown !== null ? (
    <RunView
      runId={shown}
      onNew={() => {
        setDismissed(shown);
        setRunId(null);
      }}
    />
  ) : (
    <Setup onStarted={setRunId} />
  );
}

export function ExportPage() {
  const search = useSearch({ strict: false }) as { view?: string };
  const navigate = useNavigate();
  const view: "export" | "history" = search.view === "history" ? "history" : "export";
  const setView = (v: "export" | "history") => void navigate({ to: "/export", search: v === "history" ? { view: "history" } : {} });
  return (
    <div className="space-y-4">
      <PageHeader title="Export" subtitle="Scrivi gli album del workspace nelle cartelle di destinazione, poi pulisci il workspace." />
      <Segmented
        label="Vista dell'export"
        idPrefix="export-view"
        value={view}
        onChange={setView}
        items={[
          { value: "export", label: "Export" },
          { value: "history", label: "Storico" },
        ]}
      />
      <TabPanel idPrefix="export-view" value="export" active={view === "export"}>
        <ExportFlow />
      </TabPanel>
      <TabPanel idPrefix="export-view" value="history" active={view === "history"}>
        <HistoryPanel />
      </TabPanel>
    </div>
  );
}

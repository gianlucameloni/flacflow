import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Suspense, lazy, useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary, PipelineRequest, Progress } from "../api/types";
import { MergeDialog } from "../components/AlbumDialogs";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Cover } from "../components/Cover";
import { CheckBadge } from "../components/CheckBadge";
import { AnalysisBadge } from "../components/AnalysisBadge";
import { AnalysisButton, AnalysisProgress } from "../components/AnalysisBar";
import { IntegrityButton, IntegrityProgress } from "../components/IntegrityBar";
import { IntegrityBadge } from "../components/IntegrityBadge";
import { PipelineDialog } from "../components/PipelineDialog";
import { ProviderPicker, useProviders } from "../components/ProviderPicker";
import { UndoRedo } from "../components/UndoRedo";
import { usePersistentState } from "../hooks/usePersistentState";
import { useTrackActions } from "../hooks/useTrackActions";
import { WARNING_LABELS, albumTitle, fmtDateTime, fmtDay, formatDuration } from "../lib";
import { FolderBrowser } from "./FolderBrowser";

const AllTracksView = lazy(() => import("./AllTracksView").then((m) => ({ default: m.AllTracksView })));

const STAGE_LABELS: Record<string, string> = {
  scanning: "Scansione delle cartelle",
  reading: "Lettura dei tag",
  saving: "Salvataggio",
};

function LoadingView({ progress }: { progress?: Progress | null }) {
  const pct = progress && progress.total > 0 ? Math.round((progress.done / progress.total) * 100) : null;
  return (
    <div className="card mx-auto max-w-xl space-y-3 p-6">
      <h1 className="text-lg font-semibold">Caricamento del workspace…</h1>
      <p className="text-sm text-zinc-500">
        {progress ? (STAGE_LABELS[progress.stage] ?? progress.message) : "Avvio"}
        {progress && progress.stage === "scanning" && progress.done > 0 ? ` — ${progress.done} file trovati` : ""}
        {progress && progress.stage === "reading" ? ` — ${progress.done} / ${progress.total}` : ""}
      </p>
      <div className="h-2 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800">
        <div
          className={`h-full rounded-full bg-indigo-600 transition-all ${pct === null ? "w-1/3 animate-pulse" : ""}`}
          style={pct === null ? undefined : { width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

function AlbumRow({ a, checked, onToggle }: { a: AlbumSummary; checked: boolean; onToggle: () => void }) {
  return (
    <tr className="border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/50" data-album-id={a.id}>
      <td className="px-3 py-2">
        <input type="checkbox" checked={checked} onChange={onToggle} aria-label={`Seleziona ${albumTitle(a)}`} />
      </td>
      <td className="px-3 py-2">
        <Cover albumId={a.id} has={a.cover !== null} />
      </td>
      <td className="px-3 py-2">
        <Link to="/album/$albumId" params={{ albumId: String(a.id) }} className="font-medium text-indigo-700 hover:underline dark:text-indigo-300">
          {albumTitle(a)}
        </Link>
        <div className="text-xs text-zinc-500">{a.folder_rel}</div>
      </td>
      <td className="px-3 py-2">{a.artist ?? <span className="text-zinc-400">—</span>}</td>
      <td className="px-3 py-2">{a.year ?? <span className="text-zinc-400">—</span>}</td>
      <td className="px-3 py-2 whitespace-nowrap">
        {a.track_count} {a.track_count === 1 ? "traccia" : "tracce"}
        {a.disc_count > 1 && <span className="text-zinc-500"> · {a.disc_count} dischi</span>}
        <div className="text-xs text-zinc-500">{formatDuration(a.duration)}</div>
      </td>
      <td className="px-3 py-2 whitespace-nowrap">{a.format}</td>
      <td className="px-3 py-2">
        <ProviderPicker album={a} />
      </td>
      <td className="px-3 py-2">
        <div className="flex flex-wrap gap-1">
          <IntegrityBadge integrity={a.integrity} />
          <AnalysisBadge analysis={a.analysis} />
          <CheckBadge album={a} />
          {a.exported && (
            <span
              className="badge !bg-emerald-100 !text-emerald-800 dark:!bg-emerald-950 dark:!text-emerald-300"
              title={`Ultimo export: ${fmtDateTime(a.exported.at)} (${a.exported.tracks}/${a.track_count} tracce)`}
              data-testid="album-exported"
            >
              già esportato il {fmtDay(a.exported.at)}
              {a.exported.tracks < a.track_count && ` (${a.exported.tracks}/${a.track_count})`}
            </span>
          )}
          {a.modified_tracks > 0 && (
            <span className="badge !bg-indigo-100 !text-indigo-800 dark:!bg-indigo-900/40 dark:!text-indigo-300">
              {a.modified_tracks} modificate
            </span>
          )}
          {a.warnings.map((w) => (
            <span key={w} className="badge">
              {WARNING_LABELS[w] ?? w}
            </span>
          ))}
        </div>
      </td>
    </tr>
  );
}

function AlbumList() {
  const qc = useQueryClient();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums });
  const providers = useProviders();
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const [bulk, setBulk] = useState("");
  const actions = useTrackActions();
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [merge, setMerge] = useState(false);
  const assign = useMutation({
    mutationFn: api.assignProvider,
    onSuccess: () => void qc.invalidateQueries(),
  });
  if (albums.isLoading) return <p className="text-sm text-zinc-500">Caricamento album…</p>;
  if (albums.error) return <p className="text-sm text-red-600">{albums.error.message}</p>;
  const list = albums.data ?? [];
  if (list.length === 0) return <p className="card p-6 text-center text-sm text-zinc-500">Nessun file FLAC trovato.</p>;
  const nSuggest = list.filter((a) => a.suggested_provider_id !== null && a.suggested_provider_id !== a.provider_id).length;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          className="btn"
          disabled={nSuggest === 0 || assign.isPending}
          onClick={() => assign.mutate({ use_suggestions: true })}
          title="Assegna a ogni album il provider suggerito"
        >
          Accetta tutti i suggerimenti ({nSuggest})
        </button>
        <select
          className="rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-900"
          value={bulk}
          onChange={(e) => setBulk(e.target.value)}
          aria-label="Provider per tutti gli album"
        >
          <option value="">Provider…</option>
          {(providers.data?.providers ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <button
          className="btn"
          disabled={bulk === "" || assign.isPending}
          onClick={() => assign.mutate({ provider_id: Number(bulk) })}
        >
          Assegna a tutti gli album
        </button>
        <IntegrityButton
          request={picked.size > 0 ? { album_ids: [...picked] } : { all: true }}
          label={picked.size > 0 ? `Verifica integrità (${picked.size})` : "Verifica integrità (tutti)"}
          title="Esegue flac -t sui file sorgente (solo lettura)"
        />
        <AnalysisButton
          request={picked.size > 0 ? { album_ids: [...picked] } : { all: true }}
          label={picked.size > 0 ? `Analizza (${picked.size})` : "Analizza (tutti)"}
        />
        <button className="btn" disabled={picked.size < 2} onClick={() => setMerge(true)} data-testid="merge-albums">
          Unisci album selezionati ({picked.size})…
        </button>
        <button className="btn btn-primary ml-auto" onClick={() => setRequest({ album_ids: list.map((a) => a.id) })}>
          ▶ Esegui pipeline su tutti
        </button>
      </div>
      <IntegrityProgress />
      <AnalysisProgress />
      <div className="card overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-zinc-500">
          <tr>
            <th className="px-3 py-2 font-medium" />
            <th className="px-3 py-2 font-medium" />
            <th className="px-3 py-2 font-medium">Album</th>
            <th className="px-3 py-2 font-medium">Artista</th>
            <th className="px-3 py-2 font-medium">Anno</th>
            <th className="px-3 py-2 font-medium">Tracce</th>
            <th className="px-3 py-2 font-medium">Formato</th>
            <th className="px-3 py-2 font-medium">Provider</th>
            <th className="px-3 py-2 font-medium">Stato</th>
          </tr>
        </thead>
        <tbody>
          {list.map((a) => (
            <AlbumRow
              key={a.id}
              a={a}
              checked={picked.has(a.id)}
              onToggle={() => {
                const next = new Set(picked);
                if (next.has(a.id)) next.delete(a.id);
                else next.add(a.id);
                setPicked(next);
              }}
            />
          ))}
        </tbody>
      </table>
      </div>
      <PipelineDialog request={request} title="Esegui pipeline su tutti gli album" onClose={() => setRequest(null)} />
      <MergeDialog
        open={merge}
        initialIds={[...picked]}
        actions={actions}
        onClose={() => setMerge(false)}
        onDone={() => setPicked(new Set())}
      />
    </div>
  );
}

export function WorkspacePage() {
  const qc = useQueryClient();
  const ws = useQuery({
    queryKey: ["workspace"],
    queryFn: api.workspace,
    // fallback to polling while loading, in case SSE is blocked by a proxy
    refetchInterval: (q) => (q.state.data?.status === "loading" ? 1500 : false),
  });
  const [confirmClose, setConfirmClose] = useState(false);
  const refresh = () => {
    void qc.invalidateQueries();
  };
  const close = useMutation({
    mutationFn: api.closeWorkspace,
    onSuccess: () => {
      setConfirmClose(false);
      qc.removeQueries({ queryKey: ["albums"] });
      qc.removeQueries({ queryKey: ["album-tracks"] });
      refresh();
    },
  });
  const [view, setView] = usePersistentState<"albums" | "tracks">("flacflow.viewMode", "albums");

  if (ws.isLoading) return <p className="text-sm text-zinc-500">Caricamento…</p>;
  if (ws.error) return <p className="text-sm text-red-600">Backend non raggiungibile: {ws.error.message}</p>;
  const w = ws.data;
  if (!w || w.status === "empty") return <FolderBrowser />;

  const closeButton = (
    <button className="btn" onClick={() => setConfirmClose(true)} disabled={close.isPending}>
      Chiudi workspace
    </button>
  );
  const dialog = (
    <ConfirmDialog
      open={confirmClose}
      title="Chiudere il workspace?"
      message="Le modifiche non esportate (overlay e cronologia) andranno perse. I file sorgente non vengono toccati."
      confirmLabel="Chiudi workspace"
      danger
      onConfirm={() => close.mutate()}
      onCancel={() => setConfirmClose(false)}
    />
  );

  if (w.status === "loading") {
    return (
      <div className="space-y-4">
        <LoadingView progress={w.progress} />
        <div className="text-center">{closeButton}</div>
        {dialog}
      </div>
    );
  }

  if (w.status === "error") {
    return (
      <div className="card mx-auto max-w-xl space-y-3 p-6">
        <h1 className="text-lg font-semibold text-red-600">Errore nel caricamento</h1>
        <p className="text-sm">{w.error}</p>
        {closeButton}
        {dialog}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h1 className="text-xl font-semibold">
            Workspace: <span className="font-mono text-base">{w.root_rel || w.name}</span>
          </h1>
          <p className="text-sm text-zinc-500">
            {w.album_count} album · {w.track_count} tracce
          </p>
        </div>
        <div className="ml-auto flex gap-2">
          <UndoRedo />
          {closeButton}
        </div>
      </div>
      {w.warnings && w.warnings.length > 0 && (
        <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          <b>{w.warnings.length} file non leggibili:</b>
          <ul className="mt-1 list-disc pl-5">
            {w.warnings.slice(0, 5).map((m, i) => (
              <li key={i}>{m}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="inline-flex rounded-md border border-zinc-300 p-0.5 dark:border-zinc-700" role="tablist">
        {(
          [
            ["albums", "Per album"],
            ["tracks", "Tutte le tracce"],
          ] as const
        ).map(([v, label]) => (
          <button
            key={v}
            role="tab"
            aria-selected={view === v}
            onClick={() => setView(v)}
            className={`rounded px-3 py-1 text-sm font-medium ${
              view === v ? "bg-indigo-600 text-white" : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      {view === "albums" ? (
        <AlbumList />
      ) : (
        <Suspense fallback={<p className="text-sm text-zinc-500">Caricamento…</p>}>
          <AllTracksView />
        </Suspense>
      )}
      {dialog}
    </div>
  );
}

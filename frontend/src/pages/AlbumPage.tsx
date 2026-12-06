import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { CheckBadge } from "../components/CheckBadge";
import { AnalysisBadge } from "../components/AnalysisBadge";
import { AnalysisButton, AnalysisProgress } from "../components/AnalysisBar";
import { IntegrityButton, IntegrityProgress } from "../components/IntegrityBar";
import { IntegrityBadge } from "../components/IntegrityBadge";
import { Cover } from "../components/Cover";
import { PipelineDialog } from "../components/PipelineDialog";
import { ProviderPicker } from "../components/ProviderPicker";
import { TrackWorkbench } from "../components/TrackWorkbench";
import { WARNING_LABELS, albumTitle, formatDuration } from "../lib";

export function AlbumPage({ albumId }: { albumId: number }) {
  const q = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId) });
  const [selection, setSelection] = useState<ReadonlySet<number>>(new Set());
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const tracks = q.data?.tracks;

  if (q.isLoading) return <p className="text-sm text-zinc-500">Caricamento…</p>;
  if (q.error) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-red-600">{q.error.message}</p>
        <Link to="/" className="btn">
          ← Workspace
        </Link>
      </div>
    );
  }
  const album = q.data!.album;
  const first = tracks?.[0];

  return (
    <div className="space-y-4">
      <Link to="/" className="text-sm text-indigo-700 hover:underline dark:text-indigo-300">
        ← Torna agli album
      </Link>
      <div className="card flex flex-wrap items-center gap-4 p-4">
        <Cover albumId={album.id} has={album.cover !== null} size={256} px={96} />
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-xl font-semibold">{albumTitle(album)}</h1>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            {album.artist ?? "Artista sconosciuto"}
            {album.year ? ` · ${album.year}` : ""} · {album.track_count} tracce
            {album.disc_count > 1 ? ` · ${album.disc_count} dischi` : ""} · {album.format} · {formatDuration(album.duration)}
          </p>
          <p className="mt-1 font-mono text-xs text-zinc-500">{album.folder_rel}</p>
          <div className="mt-2 flex flex-wrap items-center gap-1">
            <IntegrityBadge integrity={album.integrity} />
            <AnalysisBadge analysis={album.analysis} />
            <CheckBadge album={album} />
            {album.warnings.map((w) => (
              <span key={w} className="badge">
                {WARNING_LABELS[w] ?? w}
              </span>
            ))}
          </div>
          {first && first.pictures[0] && (
            <p className="mt-1 text-xs text-zinc-500">
              Copertina incorporata: {first.pictures[0].width}×{first.pictures[0].height} · {first.pictures[0].mime} ·{" "}
              {Math.round(first.pictures[0].size / 1024)} KB
            </p>
          )}
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="flex items-center gap-2">
            <span className="text-sm text-zinc-500">Provider</span>
            <ProviderPicker album={album} />
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <button className="btn btn-primary" onClick={() => setRequest({ album_ids: [album.id] })}>
              ▶ Esegui pipeline
            </button>
            <button className="btn" disabled={selection.size === 0} onClick={() => setRequest({ track_ids: [...selection] })}>
              Esegui sulle selezionate{selection.size > 0 ? ` (${selection.size})` : ""}
            </button>
            <IntegrityButton
              request={selection.size > 0 ? { track_ids: [...selection] } : { album_ids: [album.id] }}
              label={selection.size > 0 ? `Verifica integrità (${selection.size})` : "Verifica integrità"}
            />
            <AnalysisButton
              request={selection.size > 0 ? { track_ids: [...selection] } : { album_ids: [album.id] }}
              label={selection.size > 0 ? `Analizza (${selection.size})` : "Analizza"}
            />
          </div>
        </div>
      </div>

      <IntegrityProgress />
      <AnalysisProgress />
      {album.check_warnings.length > 0 && (
        <div className="card p-3">
          <h2 className="mb-1 text-sm font-semibold">Avvisi (controlli della pipeline)</h2>
          <ul className="space-y-0.5 text-sm">
            {album.check_warnings.map((c, i) => (
              <li
                key={i}
                className={c.severity === "error" ? "text-red-700 dark:text-red-400" : c.severity === "info" ? "text-zinc-500" : "text-amber-700 dark:text-amber-400"}
              >
                {c.message}
                {c.count > 1 ? ` (×${c.count})` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}

      {album.track_count === 0 ? (
        <div className="card p-6 text-center text-sm text-zinc-500">
          Questo album è vuoto (le tracce sono state unite o spostate). Annulla (⌘Z) per ripristinarlo.{" "}
          <Link to="/" className="text-indigo-700 hover:underline dark:text-indigo-300">
            Torna agli album
          </Link>
        </div>
      ) : (
        <TrackWorkbench
          tracks={tracks ?? []}
          allTracks={tracks ?? []}
          mode="album"
          selection={selection}
          onSelectionChange={setSelection}
        />
      )}
      <p className="text-xs text-zinc-500">
        Doppio clic / Invio / F2 = modifica · ⌘C / ⌘V copia e incolla colonne · celle evidenziate = diverse dall'originale (tooltip =
        originale) · ⌘Z / ⇧⌘Z annulla e ripristina. Valori multipli separati da «; ».
      </p>
      <PipelineDialog request={request} title={`Pipeline — ${albumTitle(album)}`} onClose={() => setRequest(null)} />
    </div>
  );
}

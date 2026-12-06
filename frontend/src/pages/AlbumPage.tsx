import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Play } from "lucide-react";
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
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { Spinner } from "../components/ui/Spinner";
import { WARNING_LABELS, WARNING_TONE, albumTitle, formatDuration, plural } from "../lib";

export function AlbumPage({ albumId }: { albumId: number }) {
  const q = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId) });
  const [selection, setSelection] = useState<ReadonlySet<number>>(new Set());
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const tracks = q.data?.tracks;

  if (q.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  if (q.error) {
    return (
      <div className="space-y-3">
        <Alert tone="error">{q.error.message}</Alert>
        <Link to="/" className="btn">
          Workspace
        </Link>
      </div>
    );
  }
  const album = q.data!.album;
  const first = tracks?.[0];

  return (
    <div className="space-y-4">
      <PageHeader
        title={albumTitle(album)}
        breadcrumb={[
          { label: "Workspace", to: "/" },
          { label: ws.data?.root_rel || ws.data?.name || album.folder_rel.split("/")[0] || "Cartella", to: "/" },
          { label: albumTitle(album) },
        ]}
        subtitle={`${album.artist ?? "Artista sconosciuto"}${album.year ? ` · ${album.year}` : ""} · ${plural(album.track_count, "traccia", "tracce")}${album.disc_count > 1 ? ` · ${album.disc_count} dischi` : ""} · ${album.format} · ${formatDuration(album.duration)}`}
      />
      <div className="card flex flex-wrap items-center gap-4 p-4">
        <Cover albumId={album.id} has={album.cover !== null} size={256} px={96} />
        <div className="min-w-0 flex-1">
          <p className="font-mono text-xs text-zinc-500 dark:text-zinc-400">{album.folder_rel}</p>
          <div className="mt-2 flex flex-wrap items-center gap-1">
            <IntegrityBadge integrity={album.integrity} />
            <AnalysisBadge analysis={album.analysis} />
            <CheckBadge album={album} />
            {album.warnings.map((w) => (
              <Badge key={w} tone={WARNING_TONE[w] ?? "neutral"}>
                {WARNING_LABELS[w] ?? w}
              </Badge>
            ))}
          </div>
          {first && first.pictures[0] && (
            <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
              Copertina incorporata: {first.pictures[0].width}×{first.pictures[0].height} · {first.pictures[0].mime} ·{" "}
              {Math.round(first.pictures[0].size / 1024)} KB
            </p>
          )}
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="flex items-center gap-2">
            <span className="text-sm text-zinc-500 dark:text-zinc-400">Provider</span>
            <ProviderPicker album={album} />
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="primary" icon={Play} onClick={() => setRequest({ album_ids: [album.id] })}>
              Esegui pipeline…
            </Button>
            <Button disabled={selection.size === 0} onClick={() => setRequest({ track_ids: [...selection] })}>
              Esegui sulle selezionate{selection.size > 0 ? ` (${selection.size})` : ""}…
            </Button>
            <IntegrityButton
              request={selection.size > 0 ? { track_ids: [...selection] } : { album_ids: [album.id] }}
              label={selection.size > 0 ? `Avvia verifica integrità (${selection.size})` : "Avvia verifica integrità"}
            />
            <AnalysisButton
              request={selection.size > 0 ? { track_ids: [...selection] } : { album_ids: [album.id] }}
              label={selection.size > 0 ? `Avvia analisi (${selection.size})` : "Avvia analisi"}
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
                className={c.severity === "error" ? "text-red-700 dark:text-red-400" : c.severity === "info" ? "text-zinc-500 dark:text-zinc-400" : "text-amber-700 dark:text-amber-400"}
              >
                {c.message}
                {c.count > 1 ? ` (×${c.count})` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}

      {album.track_count === 0 ? (
        <EmptyState title="Questo album è vuoto">
          Le tracce sono state unite o spostate: Annulla modifica (⌘Z) per riportarle qui.{" "}
          <Link to="/" className="link">
            Torna al Workspace
          </Link>
        </EmptyState>
      ) : (
        <TrackWorkbench
          tracks={tracks ?? []}
          allTracks={tracks ?? []}
          mode="album"
          selection={selection}
          onSelectionChange={setSelection}
        />
      )}
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        Doppio clic / Invio / F2 = modifica · ⌘C / ⌘V copia e incolla colonne · celle evidenziate = diverse dall'originale (tooltip =
        originale) · ⌘Z / ⇧⌘Z = Annulla modifica / Ripeti. Valori multipli separati da «; ».
      </p>
      <PipelineDialog request={request} title={`Esegui pipeline — ${albumTitle(album)}`} onClose={() => setRequest(null)} />
    </div>
  );
}

import { useQuery } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { PipelineRequest, TrackRow } from "../api/types";
import { AnalysisButton, AnalysisProgress } from "../components/AnalysisBar";
import { IntegrityButton, IntegrityProgress } from "../components/IntegrityBar";
import { PipelineDialog } from "../components/PipelineDialog";
import { TrackWorkbench } from "../components/TrackWorkbench";
import { usePersistentState } from "../hooks/usePersistentState";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Spinner } from "../components/ui/Spinner";
import { isIntegrityProblem, isSuspectVerdict, plural } from "../lib";

function matches(t: TrackRow, needle: string): boolean {
  if (t.rel_path.toLowerCase().includes(needle)) return true;
  if ((t.album_name ?? "").toLowerCase().includes(needle)) return true;
  for (const values of Object.values(t.tags)) {
    for (const v of values) if (v.toLowerCase().includes(needle)) return true;
  }
  return false;
}

/** "Tutte le tracce": one grid with every audio file of the workspace. */
export function AllTracksView() {
  const q = useQuery({ queryKey: ["all-tracks"], queryFn: api.allTracks });
  const [filter, setFilter] = useState("");
  const [albumFilter, setAlbumFilter] = useState<number | "all">("all");
  const [group, setGroup] = usePersistentState("flacflow.groupByAlbum", true);
  const [headers, setHeaders] = usePersistentState("flacflow.showAlbumHeaders", true);
  const [selection, setSelection] = useState<ReadonlySet<number>>(new Set());
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const [onlyProblems, setOnlyProblems] = useState(false);
  const [onlySuspects, setOnlySuspects] = useState(false);

  const all = q.data?.tracks;
  const albums = q.data?.albums ?? [];
  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return (all ?? []).filter(
      (t) =>
        (albumFilter === "all" || t.album_id === albumFilter) &&
        (!onlyProblems || isIntegrityProblem(t.integrity.status)) &&
        (!onlySuspects || isSuspectVerdict(t.analysis.data?.verdict)) &&
        (needle === "" || matches(t, needle)),
    );
  }, [all, filter, albumFilter, onlyProblems, onlySuspects]);
  const nSuspects = (all ?? []).filter((t) => isSuspectVerdict(t.analysis.data?.verdict)).length;
  const nProblems = (all ?? []).filter((t) => isIntegrityProblem(t.integrity.status)).length;

  if (q.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento tracce…
      </p>
    );
  if (q.error) return <Alert tone="error">{q.error.message}</Alert>;

  // only selected tracks that still exist in the data (undo may change the workspace)
  const selected = (all ?? []).filter((t) => selection.has(t.id)).map((t) => t.id);
  const runRequest = (): PipelineRequest =>
    selected.length > 0 ? { track_ids: selected } : { album_ids: albums.map((a) => a.id) };

  const toolbar = (
    <>
      <input
        className="input w-64 !py-1.5"
        placeholder="Filtra (tag, percorso, album)…"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        aria-label="Filtra"
      />
      <select
        className="select w-auto max-w-xs !py-1.5"
        value={albumFilter}
        onChange={(e) => setAlbumFilter(e.target.value === "all" ? "all" : Number(e.target.value))}
        aria-label="Filtra per album"
      >
        <option value="all">Tutti gli album</option>
        {albums.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name ?? a.folder_name}
          </option>
        ))}
      </select>
      <label className="flex items-center gap-1.5 text-sm" title="Tracce corrotte, non verificabili o con controllo fallito">
        <input type="checkbox" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} data-testid="only-problems" />
        Solo problemi ({nProblems})
      </label>
      <label className="flex items-center gap-1.5 text-sm" title="Tracce con un sospetto dall'analisi spettrale (lossy, upsampling, falso 24 bit): indicazione euristica">
        <input type="checkbox" checked={onlySuspects} onChange={(e) => setOnlySuspects(e.target.checked)} data-testid="only-suspects" />
        Solo sospetti ({nSuspects})
      </label>
      <label className="flex items-center gap-1.5 text-sm">
        <input type="checkbox" checked={group} onChange={(e) => setGroup(e.target.checked)} />
        Raggruppa per album
      </label>
      <label className={`flex items-center gap-1.5 text-sm ${group ? "" : "opacity-50"}`}>
        <input type="checkbox" checked={headers} disabled={!group} onChange={(e) => setHeaders(e.target.checked)} />
        Mostra intestazioni album
      </label>
      <span className="text-sm text-zinc-500 dark:text-zinc-400" data-testid="track-count">
        {filtered.length} / {plural(all?.length ?? 0, "traccia", "tracce")} · {plural(selected.length, "selezionata", "selezionate")}
      </span>
      {/* constant width on purpose: a toolbar that re-wraps on selection would shift the grid under the cursor */}
      <Button disabled={selected.length === 0} onClick={() => setSelection(new Set())}>
        Deseleziona
      </Button>
      <Button
        variant="primary"
        icon={Play}
        onClick={() => setRequest(runRequest())}
        title={selected.length > 0 ? `Esegui la pipeline su ${plural(selected.length, "traccia selezionata", "tracce selezionate")}` : "Esegui la pipeline su tutte le tracce"}
      >
        Esegui pipeline…
      </Button>
      <IntegrityButton
        request={selected.length > 0 ? { track_ids: selected } : { all: true }}
        label={selected.length > 0 ? `Avvia verifica integrità (${selected.length})` : "Avvia verifica integrità (tutte)"}
      />
      <AnalysisButton
        request={selected.length > 0 ? { track_ids: selected } : { all: true }}
        label={selected.length > 0 ? `Avvia analisi (${selected.length})` : "Avvia analisi (tutte)"}
      />
    </>
  );

  return (
    <div className="space-y-3">
      <IntegrityProgress />
      <AnalysisProgress />
      <TrackWorkbench
        tracks={filtered}
        allTracks={all ?? []}
        mode="all"
        groupByAlbum={group}
        showAlbumHeaders={headers}
        selection={selection}
        onSelectionChange={setSelection}
        toolbar={toolbar}
      />
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        Clic = seleziona · Maiusc = intervallo · ⌘/Ctrl = aggiungi · doppio clic / Invio / F2 = modifica · ⌘C / ⌘V copia e incolla colonne ·
        ⌘Z / ⇧⌘Z = Annulla modifica / Ripeti. Valori multipli separati da «; ».
      </p>
      <PipelineDialog request={request} title="Esegui pipeline" onClose={() => setRequest(null)} />
    </div>
  );
}

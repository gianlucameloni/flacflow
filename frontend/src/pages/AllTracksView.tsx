import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { PipelineRequest, TrackRow } from "../api/types";
import { PipelineDialog } from "../components/PipelineDialog";
import { WorkflowButtons } from "../components/WorkflowButtons";
import { TrackWorkbench } from "../components/TrackWorkbench";
import { usePersistentState } from "../hooks/usePersistentState";
import { Alert } from "../components/ui/Alert";
import { Spinner } from "../components/ui/Spinner";
import { isIntegrityProblem, isSuspectVerdict } from "../lib";
import { useT } from "../i18n";

function matches(t: TrackRow, needle: string): boolean {
  if (t.rel_path.toLowerCase().includes(needle)) return true;
  if ((t.album_name ?? "").toLowerCase().includes(needle)) return true;
  for (const values of Object.values(t.tags)) {
    for (const v of values) if (v.toLowerCase().includes(needle)) return true;
  }
  return false;
}

/** "Tutte le tracce": one grid with every audio file of the workspace. */
export function AllTracksView({ flowSlot }: { flowSlot?: HTMLElement | null }) {
  const t = useT();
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
  const countOf = (s: string) => (all ?? []).filter((t) => t.integrity.status === s).length;
  const problemsTitle = [
    t("workspace.problemsBreakdown", { corrupt: countOf("corrupt"), error: countOf("error") }),
    countOf("unverifiable") > 0 ? t("workspace.unverifiableNote", { n: countOf("unverifiable") }) : "",
  ]
    .filter(Boolean)
    .join(" ");

  if (q.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("workspace.loadingTracks")}
      </p>
    );
  if (q.error) return <Alert tone="error">{q.error.message}</Alert>;


  // scope of "Applica regole": the selected tracks, else every album
  const runRules = (ids: number[]) => setRequest(ids.length > 0 ? { track_ids: ids } : { album_ids: albums.map((a) => a.id) });
  const rulesTitle = selection.size > 0 ? t("workspace.runPipelineOnN", { n: selection.size }) : t("workspace.runThePipelineOnAll");

  const filters = (
    <>
      <div className="relative">
        <Search size={14} aria-hidden className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-zinc-500" />
        <input
          data-filter-input
          className="input w-52 !pl-7"
          placeholder={t("workspace.filterTagsPath")}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          aria-label={t("workspace.filter")}
        />
      </div>
      <select
        className="select w-auto max-w-[11rem]"
        value={albumFilter}
        onChange={(e) => setAlbumFilter(e.target.value === "all" ? "all" : Number(e.target.value))}
        aria-label={t("workspace.filterByAlbum")}
      >
        <option value="all">{t("workspace.allAlbums")}</option>
        {albums.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name ?? a.folder_name}
          </option>
        ))}
      </select>
      <label className="flex items-center gap-1.5 whitespace-nowrap text-sm" title={problemsTitle}>
        <input type="checkbox" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} data-testid="only-problems" />
        {t("workspace.onlyProblems", { n: nProblems })}
      </label>
      <label className="flex items-center gap-1.5 whitespace-nowrap text-sm" title={t("workspace.tracksFlaggedBy")}>
        <input type="checkbox" checked={onlySuspects} onChange={(e) => setOnlySuspects(e.target.checked)} data-testid="only-suspects" />
        {t("workspace.onlySuspects", { n: nSuspects })}
      </label>
    </>
  );

  return (
    <div className="space-y-3">
      <TrackWorkbench
        tracks={filtered}
        allTracks={all ?? []}
        forceColumns={[...(onlyProblems ? ["_integrity"] : []), ...(onlySuspects ? ["_analysis"] : [])]}
        mode="all"
        groupByAlbum={group}
        showAlbumHeaders={headers}
        selection={selection}
        onSelectionChange={setSelection}
        filters={filters}
        countLabel={`${filtered.length} / ${t("count.track", { n: all?.length ?? 0 })}`}
        view={{ group, setGroup, headers, setHeaders }}
        onRunPipeline={runRules}
        checkRequest={(ids) => (ids.length > 0 ? { track_ids: ids } : { all: true })}
      />
      <WorkflowButtons slot={flowSlot} onRun={() => runRules([...selection])} title={rulesTitle} />
      <PipelineDialog request={request} title={t("common.runPipeline")} onClose={() => setRequest(null)} />
    </div>
  );
}

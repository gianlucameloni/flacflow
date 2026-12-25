import { useQuery } from "@tanstack/react-query";
import { Search, SlidersHorizontal } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { PipelineRequest, TrackRow } from "../api/types";
import { PipelineDialog } from "../components/PipelineDialog";
import { WorkflowButtons } from "../components/WorkflowButtons";
import { TrackWorkbench } from "../components/TrackWorkbench";
import { useRememberVisit, useVisit } from "../hooks/useVisit";
import { usePersistentState } from "../hooks/usePersistentState";
import { Alert } from "../components/ui/Alert";
import { Spinner } from "../components/ui/Spinner";
import { isIntegrityProblem, isMissingRequired, isSuspectVerdict } from "../lib";
import { useT } from "../i18n";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";

function matches(t: TrackRow, needle: string): boolean {
  if (t.rel_path.toLowerCase().includes(needle)) return true;
  if ((t.album_name ?? "").toLowerCase().includes(needle)) return true;
  for (const values of Object.values(t.tags)) {
    for (const v of values) if (v.toLowerCase().includes(needle)) return true;
  }
  return false;
}

type Show = "all" | "modified" | "missing" | "problems" | "suspects";

// the "Show" choice lives for the session only: it survives the switch to "By album" and back, not a workspace change
let shownChoice: { ws: string; value: Show } | null = null;

/** "Tutte le tracce": one grid with every audio file of the workspace. */
export function AllTracksView({ flowSlot, hiddenAlbums, asideToggle }: { asideToggle: ReactNode; hiddenAlbums: ReadonlySet<number>; flowSlot?: HTMLElement | null }) {
  const t = useT();
  const q = useQuery({ queryKey: ["all-tracks"], queryFn: api.allTracks });
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace }).data;
  const visit = useVisit<{ filter: string; chosenAlbum: number | "all"; show: Show; tracks: number[] }>("workspace.tracks." + ws?.id);
  const [filter, setFilter] = useState(visit.initial?.filter ?? "");
  const [chosenAlbum, setAlbumFilter] = useState<number | "all">(visit.initial?.chosenAlbum ?? "all");
  const [group, setGroup] = usePersistentState("flacflow.groupByAlbum", true);
  const [headers, setHeaders] = usePersistentState("flacflow.showAlbumHeaders", true);
  const [selection, setSelection] = useState<ReadonlySet<number>>(() => new Set(visit.initial?.tracks));
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const wsKey = ws?.root_rel ?? "";
  const [show, setShowState] = useState<Show>(() => visit.initial?.show ?? (shownChoice && shownChoice.ws === wsKey ? shownChoice.value : "all"));
  useRememberVisit(visit, () => ({ filter, chosenAlbum, show, tracks: [...selection] }));
  const setShow = (v: Show) => {
    shownChoice = { ws: wsKey, value: v };
    setShowState(v);
  };
  const wsLoaded = useWorkspaceLoaded();
  const albumsQ = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const onlyProblems = show === "problems";
  const onlySuspects = show === "suspects";

  const all = useMemo(() => q.data?.tracks.filter(track => !hiddenAlbums.has(track.album_id)), [q.data, hiddenAlbums]);
  const albums = (q.data?.albums ?? []).filter(album => !hiddenAlbums.has(album.id));
  const albumFilter = chosenAlbum !== "all" && hiddenAlbums.has(chosenAlbum) ? "all" : chosenAlbum;
  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return (all ?? []).filter(
      (t) =>
        (albumFilter === "all" || t.album_id === albumFilter) &&
        (show !== "modified" || t.modified_keys.length > 0) &&
        (show !== "missing" || isMissingRequired(t.tags)) &&
        (!onlyProblems || isIntegrityProblem(t.integrity.status)) &&
        (!onlySuspects || isSuspectVerdict(t.analysis.data?.verdict)) &&
        (needle === "" || matches(t, needle)),
    );
  }, [all, filter, albumFilter, show, onlyProblems, onlySuspects]);
  const nSuspects = (all ?? []).filter((t) => isSuspectVerdict(t.analysis.data?.verdict)).length;
  const nModified = (all ?? []).filter((t) => t.modified_keys.length > 0).length;
  const nMissing = (all ?? []).filter((t) => isMissingRequired(t.tags)).length;
  const nProblems = (all ?? []).filter((t) => isIntegrityProblem(t.integrity.status)).length;
  const countOf = (s: string) => (all ?? []).filter((t) => t.integrity.status === s).length;
  const problemsTitle = [
    t("workspace.problemsBreakdown", { corrupt: countOf("corrupt"), error: countOf("error") }),
    countOf("unverifiable") > 0 ? t("workspace.unverifiableNote", { n: countOf("unverifiable") }) : "",
  ]
    .filter(Boolean)
    .join(" ");

  const counts: Record<Show, number> = { all: all?.length ?? 0, modified: nModified, missing: nMissing, problems: nProblems, suspects: nSuspects };
  // a choice whose tracks are all gone (fixed, undone) falls back to everything
  useEffect(() => {
    if (q.isSuccess && show !== "all" && counts[show] === 0) setShow("all");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.isSuccess, show, counts[show]]);


  // scope of "Applica regole": the selected tracks, else every album
  const ruleAlbums = (albumsQ.data ?? []).filter((a) => !a.version_status).map((a) => a.id);
  const ruleIds = new Set(ruleAlbums);
  const selectedIds = (all ?? []).filter(track => selection.has(track.id) && ruleIds.has(track.album_id)).map(track => track.id);
  const selecting = selection.size > 0;
  const runRules = () => {
    if (selecting) {
      // An ineligible selection must never fall back to all albums.
      if (selectedIds.length) setRequest({ track_ids: selectedIds });
    } else if (ruleAlbums.length) {
      setRequest({ album_ids: ruleAlbums });
    }
  };
  const skipped = selection.size - selectedIds.length;
  const rulesTitle = selecting
    ? skipped ? t("workspaceReview.eligibleSelection", { selected: selection.size, n: selectedIds.length })
      : t("workspace.runRulesOnN", { n: selectedIds.length })
    : ruleAlbums.length === albumsQ.data?.length ? t("workspace.runTheRulesOnAll")
      : t("workspaceReview.eligibleAlbums", { n: ruleAlbums.length });

  const textFilter = (
    <div className="relative">
      <Search size={14} aria-hidden className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-zinc-500 dark:text-zinc-400" />
      <input
        data-filter-input
        className="input w-52 !pl-7"
        placeholder={t("workspace.filterTagsPath")}
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        aria-label={t("workspace.filter")}
      />
    </div>
  );
  const filters = (
    <>
      <label className="flex items-center gap-1 whitespace-nowrap text-sm text-zinc-600 dark:text-zinc-400">
        {t("workspace.albumLabel")}
        <select
          className="select w-auto max-w-[11rem]"
          value={albumFilter}
          onChange={(e) => setAlbumFilter(e.target.value === "all" ? "all" : Number(e.target.value))}
          aria-label={t("workspace.filterByAlbum")}
          data-testid="album-filter"
        >
          <option value="all">{t("workspace.albumFilterAll")}</option>
          {albums.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name ?? a.folder_name}
            </option>
          ))}
        </select>
      </label>
      {asideToggle}
      <label className="flex items-center gap-1 whitespace-nowrap text-sm text-zinc-600 dark:text-zinc-400">
        {t("workspace.showLabel")}
        <select className="select w-auto" value={show} onChange={(e) => setShow(e.target.value as Show)} aria-label={t("workspace.showLabel")} data-testid="show-filter">
          <option value="all" data-testid="show-all">{t("workspace.showAll", { n: counts.all })}</option>
          <option value="modified" disabled={counts.modified === 0} data-testid="show-modified">{t("workspace.showModified", { n: counts.modified })}</option>
          <option value="missing" disabled={counts.missing === 0} data-testid="show-missing">{t("workspace.showMissing", { n: counts.missing })}</option>
          <option value="problems" disabled={counts.problems === 0} title={problemsTitle} data-testid="only-problems">{t("workspace.showProblems", { n: counts.problems })}</option>
          <option value="suspects" disabled={counts.suspects === 0} title={t("workspace.tracksFlaggedBy")} data-testid="only-suspects">{t("workspace.showSuspects", { n: counts.suspects })}</option>
        </select>
      </label>
    </>
  );

  const loading = q.isLoading || albumsQ.isLoading ? (
    <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
      <Spinner /> {t("workspace.loadingTracks")}
    </p>
  ) : q.error || albumsQ.error ? (
    <Alert tone="error">{(q.error ?? albumsQ.error)?.message}</Alert>
  ) : null;

  return (
    <div className="space-y-3">
      {/* the flow buttons come from the albums query: they are there before the tracks have loaded */}
      <WorkflowButtons
        slot={flowSlot} onRun={runRules} title={rulesTitle}
        selectedTracks={selecting ? selectedIds.length : undefined}
        runDisabled={selecting ? !selectedIds.length : !ruleAlbums.length}
      />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-500 dark:text-zinc-400">
        <h2 className="flex items-center gap-1.5 font-semibold uppercase tracking-wide">
          <SlidersHorizontal size={14} aria-hidden />{t("workspaceReview.manual")}
        </h2>
        <span className="h-px flex-1 bg-zinc-200 dark:bg-zinc-700" aria-hidden />
        <span data-testid="tracks-scope">
          {rulesTitle} · {t("workspaceReview.exportScope")}
        </span>
      </div>
      {loading ?? (
        <TrackWorkbench
          tracks={filtered}
          allTracks={q.data?.tracks ?? []}
          forceColumns={[...(onlyProblems ? ["_integrity"] : []), ...(onlySuspects ? ["_analysis"] : [])]}
          mode="all"
          groupByAlbum={group}
          showAlbumHeaders={headers}
          selection={selection}
          onSelectionChange={setSelection}
          filter={textFilter}
          filters={filters}
          selectionExtra={asideToggle}
          countLabel={`${filtered.length} / ${t("count.track", { n: all?.length ?? 0 })}`}
          view={{ group, setGroup, headers, setHeaders }}
          onRunPipeline={runRules}
          checkRequest={(ids) => (ids.length > 0 ? { track_ids: ids } : hiddenAlbums.size ? { album_ids: albums.map(a => a.id) } : { all: true })}
        />
      )}
      <PipelineDialog request={request} title={rulesTitle} onClose={() => setRequest(null)} />
    </div>
  );
}

import { albumsByArtist } from "../albumOrder";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, useLocation, useRouter, useSearch } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, Check, ChevronDown, ChevronRight, ExternalLink, Info, Play, Square, X } from "lucide-react";
import { createContext, useCallback, useContext, useImperativeHandle, type Ref, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, request } from "../api/client";
import type { Review } from "../api/reviews";
import { previewId, readPreview, savedSelection } from "../api/preview";
import { hasAnyIntl } from "../grid/intl";
import { DESTINATIONS, destLabel, type Destination } from "../api/types";
import { TRACK_TAGS_DRAWER_ID, TrackTagsDrawer, type TrackTagsSide } from "../components/TrackTagsDrawer";
import type { AlbumSummary, Tier, DestAlbumCheck, DestCheckState, ExportPlan, PlanItem, RunAlbum } from "../api/types";
import { LinerNotes } from "../components/LinerNotes";
import { AlbumFolderSuffix } from "../components/AlbumFolderSuffix";
import { AlbumStatus } from "../components/AlbumStatus";
import { SourceBadge } from "../components/SourceBadge";
import { albumStatus } from "../components/statusModel";
import { RunOutcomes } from "../components/ExportOutcomes";
import { runOutcomeWarnings } from "../components/exportWarnings";
import { ExportRecovery } from "../components/ExportRecovery";
import { ExportAudit } from "../components/ExportAudit";
import { actions, matchesPreview, previewAction, previewRows, summarize, type Action, type Category, type PreviewRow, type PreviewSelection } from "../components/exportPreviewModel";
import { ExportSpace } from "../components/ExportSpace";
import { useExportListen } from "../components/ExportListen";
import { ExportTree } from "../components/ExportTree";
import { ConflictAnalysis } from "../components/ConflictAnalysis";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { CleanupReportView } from "../components/CleanupReportView";
import { FlowSteps } from "../components/FlowSteps";
import { stopExportMessage, fmtEta } from "../components/JobsBar";
import { PipelineDialog } from "../components/PipelineDialog";
import { toast } from "../components/Toast";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { PathText } from "../components/ui/PathText";
import { Field } from "../components/ui/Field";
import { PageHeader } from "../components/ui/PageHeader";
import { Progress } from "../components/ui/Progress";
import { Segmented } from "../components/ui/Tabs";
import { Section } from "../components/ui/Section";
import { Spinner } from "../components/ui/Spinner";
import { HISTORY_EVENT, toastUndoable } from "../hooks/useHistory";
import { useFlowStatus } from "../hooks/useFlowStatus";
import { usePersistentState } from "../hooks/usePersistentState";
import { albumTitle, fmtSize } from "../lib";
import { type ErrorGroup, groupPlanErrors, splitTechnical } from "./planErrors";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { exportReturnForSetup, rememberExportReturn, type ExportAlbumSearch } from "./exportReturn";
import { readExportSuffixes, saveExportSuffixes } from "./exportSuffixes";
import { labelMap, useT, type MessageKey, type MsgText } from "../i18n";
import { QueryState } from "../components/ui/QueryState";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

type PreviewInput = Parameters<typeof api.exportPlan>[0];
type PreviewStatus =
  | { input: PreviewInput; status: "loading" | "ready" }
  | { input: PreviewInput; status: "failed"; error: string };
type TagsItem = Pick<PlanItem, "track_id" | "destination" | "src_rel" | "path">;
type TagsSelection = { item: TagsItem; side: TrackTagsSide; token: string; profileId: number };

function showsTags(selected: TagsSelection | null, side: TrackTagsSide, item: TagsItem) {
  return selected?.side === side && selected.item.track_id === item.track_id && selected.item.destination === item.destination;
}

const STATUS_LABEL = labelMap("runStatus");

/** The destination check's own lines are shown by DestCheckWarnings (present = conflicts block, duplicate = notes). */
const isDestCheck = (w: MsgText) => typeof w === "object" && !!w && typeof w.code === "string" && w.code.startsWith("destcheck.");
/** Plan warnings of one tier (backend core/tiers.py), without the destination check's lines. */
const planWarnings = (plan: ExportPlan, tier: Tier) => plan.warnings.filter((w, i) => plan.warning_tiers[i] === tier && !isDestCheck(w));

/** FLAC / MP3 / Opus / AAC of the plan or run on screen (the third destination depends on the codec). */
const DestLabelCtx = createContext<Partial<Record<Destination, MsgText>>>({});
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
function PlanMessage({ msg, tone }: { msg: MsgText; tone: "error" | "warn" }) {
  const t = useT();
  const { summary, detail } = tone === "error" ? splitTechnical(msg) : { summary: t.msg(msg), detail: null };
  const Icon = tone === "error" ? X : AlertTriangle;
  return (
    <div className={`font-sans ${tone === "error" ? "text-red-700 dark:text-red-400" : "text-amber-700 dark:text-amber-400"}`}>
      <div className="flex items-start gap-1">
        <Icon size={12} aria-hidden className="mt-0.5 shrink-0" /> <span>{summary}</span>
      </div>
      {detail && (
        <details className="ml-4 text-zinc-600 dark:text-zinc-400">
          <summary className="cursor-pointer text-xs">{t("export.technicalDetail")}</summary>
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
  onExclude,
  onShowRows,
  onEditFolder,
}: {
  groups: ErrorGroup[];
  albums: AlbumSummary[];
  onRunPipeline: (albumId: number) => void;
  onForce: (trackIds: number[]) => void;
  onExclude: (albumIds: number[]) => void;
  onShowRows: () => void;
  onEditFolder: (albumId: number) => void;
}) {
  const t = useT();
  const byAlbum = new Map<number, ErrorGroup[]>();
  for (const g of groups) byAlbum.set(g.albumId, [...(byAlbum.get(g.albumId) ?? []), g]);
  return (
    <div className="space-y-2" data-testid="plan-error-groups">
      {[...byAlbum.entries()].map(([albumId, gs]) => {
        const onlyCorrupt = gs.every((g) => g.kind === "corrupt");
        const a = albums.find((x) => x.id === albumId);
        const sug = a && a.provider_id === null ? a.suggested_provider_name : null;
        return (
          <div key={albumId} className="space-y-2 rounded-control border border-red-300 bg-red-50 p-3 text-sm dark:border-red-800 dark:bg-red-950/30" data-testid="error-album">
            <div className="flex flex-wrap items-center gap-2">
              <strong className="wrap-anywhere">{gs[0]?.albumName}</strong>
              <span className="ml-auto flex flex-wrap items-center gap-2">
                {!onlyCorrupt && (
                  <Link to="/album/$albumId" params={{ albumId: String(albumId) }} className="btn btn-sm" data-testid="open-album">
                    <ExternalLink size={14} aria-hidden /> {t("export.openAlbum")}
                  </Link>
                )}
                {!onlyCorrupt && (
                  <Button size="sm" icon={Play} data-testid="run-pipeline-album" title={sug ? t("export.assignSuggestedTitle", { name: sug }) : undefined} onClick={() => onRunPipeline(albumId)}>
                    {sug ? t("export.assignAndRun", { name: sug }) : t("common.runRules2")}
                  </Button>
                )}
                {a && gs.some((g) => g.kind === "collision" || g.kind === "edition-suffix") && (
                  <Button size="sm" onClick={() => onEditFolder(albumId)}>{t("export.editionControl")}</Button>
                )}
                <Button size="sm" data-testid="exclude-album" onClick={() => onExclude([albumId])}>
                  {t("export.excludeAlbum")}
                </Button>
              </span>
            </div>
            <ul className="space-y-2">
              {gs.map((g) => {
                const tracks = g.affected.map(({ item, values }) => (
                  <div key={item.track_id} className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="break-all">
                      {[item.disc_number && t("planErr.disc") + " " + item.disc_number,
                        item.track_number && t("common.track") + " " + item.track_number,
                        item.src_rel, ...values].filter(Boolean).join(" · ")}
                    </span>
                    <Link to="/album/$albumId" params={{ albumId: String(albumId) }} search={{ track: item.track_id }}
                      className="link" data-testid="open-track">
                      {t("planErr.openTrack")}
                    </Link>
                  </div>
                ));
                const raw = g.messages[0] ? splitTechnical(g.messages[0]) : null;
                return (
                  <li key={g.key} className="space-y-0.5" data-testid="error-group">
                    <div className="flex flex-wrap items-center gap-2">
                      <X size={14} aria-hidden className="shrink-0 text-red-700 dark:text-red-400" />
                      <span className="font-medium text-red-800 dark:text-red-300">{g.title}</span>
                      {g.forceable.length > 0 && (
                        <Button size="sm" variant="danger-ghost" data-testid="force-group" onClick={() => onForce(g.forceable)}>
                          {t("export.force")}
                        </Button>
                      )}
                    </div>
                    {tracks.length > 1 ? (
                      <details className="ml-5 space-y-1">
                        <summary className="cursor-pointer text-xs">{t("count.track", { n: tracks.length })}</summary>
                        {tracks}
                      </details>
                    ) : tracks.length === 1 && <div className="ml-5">{tracks}</div>}
                    {(g.cause || raw?.detail) && (
                      <details className="ml-5 text-xs text-zinc-600 dark:text-zinc-400">
                        <summary className="cursor-pointer">{t("export.technicalDetail")}</summary>
                        {g.cause && <p>{g.cause}</p>}
                        {raw?.detail && <code className="break-all">{raw.detail}</code>}
                        {!raw?.detail && g.kind !== "missing-tag" && g.kind !== "corrupt" && g.messages[0] && <p>{t.msg(g.messages[0])}</p>}
                      </details>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
      <button className="link text-xs" onClick={onShowRows}>
        {t("export.showTheRows")}
      </button>
    </div>
  );
}

// ------------------------------------------------------------------ plan: split warnings (one block per album)

function SplitWarnings({ plan, fix }: { plan: ExportPlan; fix: { pending: boolean; run: (albumId: number) => void } }) {
  const t = useT();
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
                <code>{f.folder || t("export.rootFolder")}</code> — {t("count.track", { n: f.count })}
                {f.main ? "" : ` (${t("export.anomalous")})`}
              </li>
            ))}
          </ul>
        );
        return (
          <div key={albumId} className="space-y-1 text-sm" data-testid="plan-split">
            <div className="flex flex-wrap items-center gap-2">
              <AlertTriangle size={14} aria-hidden className="shrink-0 text-amber-700 dark:text-amber-400" />
              <strong>{first.album_name}</strong> {t("export.wouldBeWritten")}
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
              {t("export.culprits", { list: first.culprits.map((c) => `${c.title || c.src_rel}`).join(", ") })}
            </div>
            <div className="text-xs">
              {t("export.hintAlbumartist")}{" "}
              {first.fixable ? (
                <Button size="sm" disabled={fix.pending} onClick={() => fix.run(albumId)}>
                  {t("export.setAlbumartistOn")}
                </Button>
              ) : (
                <span className="text-zinc-500 dark:text-zinc-400">{t("export.automaticFixNot")}</span>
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
  const t = useT();
  const label = useDestLabel();
  const extras = plan.extras ?? [];
  const manifests = plan.manifests ?? [];
  const playlists = plan.playlists ?? [];
  const checksums = plan.checksums ?? [];
  const lrcs = plan.lrcs ?? [];
  if (extras.length === 0 && manifests.length === 0 && playlists.length === 0 && checksums.length === 0 && lrcs.length === 0) return null;
  const ids = [...new Set([...extras, ...manifests, ...playlists, ...checksums, ...lrcs].map((x) => x.album_id))];
  const parts = [
    extras.length > 0 && t("export.extraFilesN", { n: extras.length }),
    manifests.length > 0 && `${t("export.manifestsN", { n: manifests.length })} (flacflow.json)`,
    playlists.length > 0 && t("export.playlistsN", { n: playlists.length }),
    checksums.length > 0 && t("export.checksumsN", { n: checksums.length }),
    lrcs.length > 0 && t("export.lrcsN", { n: lrcs.length }),
  ].filter(Boolean);
  return (
    <div className="space-y-1 text-sm" data-testid="plan-extras">
      <div className="font-medium">{t("export.extrasSummary", { list: parts.join(", ") })}</div>
      <ul className="space-y-0.5">
        {ids.map((id) => {
          const ex = extras.filter((x) => x.album_id === id);
          const mf = manifests.filter((x) => x.album_id === id);
          const pl = playlists.filter((x) => x.album_id === id);
          const ck = checksums.filter((x) => x.album_id === id);
          const lr = lrcs.filter((x) => x.album_id === id);
          return (
            <li key={id} data-testid="plan-extras-album">
              <details>
                <summary className="cursor-pointer">
                  <span className="font-medium">{plan.albums[String(id)] ?? t("common.album")}</span>{" "}
                  <span className="text-zinc-500 dark:text-zinc-400">
                    {[ex.length > 0 && t("export.extraFilesN", { n: ex.length }), mf.length > 0 && "manifest", pl.length > 0 && t("export.playlistsN", { n: pl.length }), ck.length > 0 && t("export.checksumsN", { n: ck.length }), lr.length > 0 && t("export.lrcsN", { n: lr.length })]
                      .filter(Boolean)
                      .join(" + ")}
                  </span>
                </summary>
                <ul className="ml-5 list-disc font-mono text-xs">
                  {[...ex, ...mf, ...pl, ...ck, ...lr].map((x, i) => (
                    <li key={`${x.path}-${i}`} className={x.errors.length ? "text-red-700 dark:text-red-400" : ""}>
                      <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">{label(x.destination)}</span>
                      {x.path || t("export.noPath")}
                      {x.exists && ` (${t("export.exists")})`}
                      {x.errors.map((e, i) => (
                        <span key={i} className="ml-2 font-sans">
                          {t.msg(e)}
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

// ------------------------------------------------------------------ plan: destination check (14.3)

/** What the destination check found for the albums of the plan (non blocking). */
function destCheckEntries(plan: ExportPlan, live: DestCheckState | undefined): { id: string; check: DestAlbumCheck }[] {
  const useLive =
    !!live &&
    live.profile_id === plan.profile_id &&
    live.destinations.length === plan.destinations.length &&
    live.destinations.every((d) => plan.destinations.includes(d));
  const albums = useLive ? live!.albums : plan.destination_check.albums;
  return plan.album_ids.flatMap((id) => {
    const check = albums[String(id)];
    if (!check) return [];
    return [{ id: String(id), check: plan.album_folder_suffixes[id] ? { ...check, present: [] } : check }];
  });
}

/** What the destination check found: `present` lines belong to the conflicts block (a decision), `duplicate` ones to the notes. */
function DestCheckWarnings({ plan, kind }: { plan: ExportPlan; kind: "present" | "duplicate" }) {
  const t = useT();
  const live = useQuery({ queryKey: ["dest-check"], queryFn: api.destCheck, refetchInterval: (q) => (q.state.data?.running ? 2000 : false) });
  const entries = destCheckEntries(plan, live.data).filter((e) => (kind === "present" ? e.check.present.length > 0 : e.check.duplicates.length > 0));
  const running = kind === "present" && (live.data?.running || plan.destination_check.state === "running");
  if (entries.length === 0 && !running) return null;
  return (
    <ul className="space-y-1 text-sm" data-testid={kind === "present" ? "plan-dest-check" : "plan-dest-duplicates"}>
      {running && <li className="text-xs text-zinc-500 dark:text-zinc-400">{t("export.destinationCheckIn")}</li>}
      {entries.map(({ id, check }) => (
        <li key={id} data-testid="plan-dest-album">
          <details>
            <summary className="cursor-pointer">
              «{check.name}»:{" "}
              {kind === "present" ? t("status.alreadyExported", { list: [...new Set(check.present.map((p) => t.msg(p.label)))].join(", ") }) : t("export.likelyDuplicate")}
            </summary>
            <div className="ml-5 mt-1 space-y-1 text-xs text-zinc-700 dark:text-zinc-300">
              {kind === "present" &&
                check.present.map((p) => (
                  <div key={p.destination}>
                    {t.rich("export.folderContains", { label: t.msg(p.label), folder: <code className="break-all">{p.folder}</code>, n: p.total })}
                    <ul className="list-disc font-mono">
                      {p.files.map((f) => (
                        <li key={f} className="break-all">{f}</li>
                      ))}
                    </ul>
                    {p.total > p.files.length && <div>{t("export.andOtherFiles", { n: p.total - p.files.length })}</div>}
                  </div>
                ))}
              {kind === "duplicate" &&
                check.duplicates.map((d) => (
                  <div key={d.destination}>
                    {t("export.sameAudioIn", { n: d.tracks })}
                    <ul className="list-disc font-mono">
                      {d.paths.map((f) => (
                        <li key={f} className="break-all">{f}</li>
                      ))}
                    </ul>
                    {d.truncated && <div>{t("export.partialSearchOnly")} <code className="break-all">{d.search}</code>.</div>}
                  </div>
                ))}
            </div>
          </details>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ plan: detailed rows

type ShowRows = (selection?: PreviewSelection) => void;

function PlanTable({
  showRef,
  listenInput,
  plan,
  albumNames,
  onForce,
  onOpenTags,
  openTags,
  allRows,
  initialFilter,
}: {
  plan: ExportPlan;
  albumNames: Record<string, string>;
  listenInput: PreviewInput | null;
  onForce: (trackId: number, on: boolean) => void;
  onOpenTags: (side: TrackTagsSide, item: TagsItem, opener: HTMLButtonElement) => void;
  openTags: TagsSelection | null;
  showRef: Ref<ShowRows>;
  allRows: PreviewRow[];
  initialFilter: "all" | "errors" | "existing";
}) {
  const t = useT();
  const { actions: listen, comparison } = useExportListen(plan, listenInput);
  const [filter, setFilter] = useState<"all" | "errors" | "existing">(initialFilter);
  const [dest, setDest] = useState<"all" | Destination>("all");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(300);
  const [view, setView] = useState<"list" | "tree">("list");
  const [category, setCategory] = useState<Category | "all">("all");
  const [action, setAction] = useState<Action | "all">("all");
  const results = useRef<HTMLParagraphElement>(null);
  const reset = useCallback((selection?: PreviewSelection, errors = false) => {
    setQ("");
    setLimit(300);
    setFilter(errors ? "errors" : "all");
    setDest(selection?.destination ?? "all");
    setCategory(selection?.category ?? "all");
    setAction(selection?.action ?? "all");
  }, []);
  useEffect(() => reset(undefined, initialFilter === "errors"), [plan.token, initialFilter, reset]);
  useImperativeHandle(showRef, () => selection => {
    reset(selection, !selection && initialFilter === "errors");
    requestAnimationFrame(() => results.current?.focus());
  }, [reset, initialFilter]);
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return allRows.filter(row => matchesPreview(row, dest, category, action, filter, needle));
  }, [allRows, filter, dest, q, category, action]);
  const shown = rows.slice(0, limit);
  const label = useDestLabel();
  const dests = DESTINATIONS.filter((d) => plan.destinations.includes(d));
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <Segmented
          size="sm"
          label={t("export.rowFilter")}
          value={filter}
          onChange={setFilter}
          items={[
            { value: "all", label: t("export.filterAll", { n: allRows.length }) },
            { value: "errors", label: t("export.filterErrors", { n: allRows.filter(r => r.errors.length).length }) },
            { value: "existing", label: t("export.filterExisting", { n: plan.existing_count }) },
          ]}
        />
        {plan.destinations.length > 1 && (
          <Segmented
            size="sm"
            label={t("export.destination")}
            value={dest}
            onChange={setDest}
            items={[
              { value: "all" as const, label: dests.map(label).join(" + ") },
              ...dests.map((d) => ({ value: d, label: label(d) })),
            ]}
          />
        )}
        <label className="flex flex-wrap items-center gap-2 text-sm">{t("preview.type")}
          <select className="select w-auto" value={category} onChange={e => setCategory(e.target.value as Category | "all")}>
            <option value="all">{t("preview.any")}</option>
            <option value="audio">{t("preview.audio")}</option>
            <option value="extras">{t("preview.extras")}</option>
          </select>
        </label>
        <label className="flex flex-wrap items-center gap-2 text-sm">{t("preview.action")}
          <select className="select w-auto" value={action} onChange={e => setAction(e.target.value as Action | "all")}>
            <option value="all">{t("preview.any")}</option>
            {actions.map(a => <option key={a} value={a}>{t(`preview.${a}`)}</option>)}
          </select>
        </label>
        <input className="input w-56 max-w-full" placeholder={t("export.filter")} aria-label={t("export.filterTheRows")} value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <Segmented size="sm" value={view} onChange={setView} label={t("export.outputView")}
        items={[{ value: "list", label: t("export.outputList") }, { value: "tree", label: t("export.outputTree") }]} />
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <p tabIndex={-1} ref={results} role="status" data-testid="preview-results" className="scroll-mt-24">
          {t("preview.results", { visible: view === "tree" ? rows.length : shown.length, matches: rows.length, total: allRows.length })}
        </p>
        <Button size="sm" onClick={() => reset()}>{t("preview.reset")}</Button>
        <span>{t("preview.scope")}</span>
      </div>
      {comparison}
      {view === "tree" ? (
        <ExportTree
          listen={listen}
          key={plan.token}
          rows={rows}
          ready={plan.ok && !!listenInput}
          plan={plan}
          onTags={(row, opener) => onOpenTags("destination", row, opener)}
          tagsAvailable={!!listenInput}
          tagsOpen={(row) => showsTags(openTags, "destination", row)}
        />
      ) :
      <div className="card max-h-[28rem] overflow-auto" data-testid="plan-table">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 z-10 bg-zinc-100 dark:bg-zinc-800">
            <tr>
              <th className="px-2 py-1">{t("common.source")}</th>
              <th className="px-2 py-1">{t("export.destinationRelativePath")}</th>
              <th className="px-2 py-1">{t("preview.action")}</th>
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
                    <Badge>{label(d)}</Badge> <span className="text-zinc-500 dark:text-zinc-400">{t("export.baseFolder")}</span>{" "}
                    <code data-testid="plan-base">
                      <PathText path={`${(plan.bases[d] ?? "").replace(/\/+$/, "")}/`} />
                    </code>
                  </td>
                </tr>
                {list.map((r) => {
                  const sourceOpen = showsTags(openTags, "source", r);
                  const destinationOpen = showsTags(openTags, "destination", r);
                  const destinationPath = r.kind === "track" && r.path ? (
                    <button
                      type="button"
                      className="link min-w-0 wrap-anywhere text-left aria-expanded:font-semibold"
                      data-testid="plan-destination-tags"
                      title={t("export.showDestinationTags")}
                      aria-label={t("export.showDestinationTagsFor", { path: r.path, destination: label(d) })}
                      aria-expanded={destinationOpen}
                      aria-controls={destinationOpen ? TRACK_TAGS_DRAWER_ID : undefined}
                      disabled={!listenInput}
                      onClick={(e) => onOpenTags("destination", r, e.currentTarget)}
                    >
                      <span data-testid="plan-path">{r.path}</span>
                    </button>
                  ) : r.path ? (
                    <span data-testid="plan-path">{r.path}</span>
                  ) : (
                    <em className="text-red-700 dark:text-red-400">{t("export.noPath")}</em>
                  );
                  return (
                    <tr key={r.id} className={`border-t border-zinc-100 align-top dark:border-zinc-800 ${r.errors.length ? "bg-red-50 dark:bg-red-950/30" : ""}`} data-error={r.errors.length > 0}>
                      <td className="wrap-anywhere px-2 py-1 font-mono text-zinc-500 dark:text-zinc-400" title={albumNames[String(r.album_id)]}>
                        {r.kind === "track" ? (
                          <button
                            type="button"
                            className="link wrap-anywhere text-left aria-expanded:font-semibold"
                            data-testid="plan-row-open"
                            title={t("export.showSourceTags")}
                            aria-label={t("export.showSourceTagsFor", { path: r.src_rel })}
                            aria-expanded={sourceOpen}
                            aria-controls={sourceOpen ? TRACK_TAGS_DRAWER_ID : undefined}
                            onClick={(e) => onOpenTags("source", r, e.currentTarget)}
                          >
                            {r.src_rel}
                          </button>
                        ) : r.src_rel}
                      </td>
                      <td className="wrap-anywhere px-2 py-1 font-mono">
                        {r.kind === "track" ? <div className="flex items-start gap-1">{listen(r)}{destinationPath}</div> : destinationPath}
                        {r.kind === "track" && r.usb?.images.map((image, i) => (
                          <p key={i} className="font-sans text-xs text-zinc-500 dark:text-zinc-400">
                            {t("usb.embedded", { width: image.width, height: image.height, size: image.bytes })}
                          </p>
                        ))}
                        {r.kind === "cover" && r.artwork && (
                          <p className="font-sans text-xs text-zinc-500 dark:text-zinc-400">
                            {t("usb.external", { width: r.artwork.width, height: r.artwork.height, size: r.artwork.bytes })}
                          </p>
                        )}
                        {r.errors.map((e, i) => (
                          <PlanMessage key={i} msg={e} tone="error" />
                        ))}
                        {r.warnings.map((e, i) => (
                          <PlanMessage key={i} msg={e} tone="warn" />
                        ))}
                      </td>
                      <td className="whitespace-nowrap px-2 py-1">
                        {plan.ok && listenInput || r.errors.length || !r.path
                          ? <Badge>{previewAction(r, t)}</Badge>
                          : r.exists && <Badge>{t("export.exists")}</Badge>}
                      </td>
                      <td className="whitespace-nowrap px-2 py-1">
                        {r.kind === "track" && (r.integrity === "corrupt" || r.forced) && (
                          <label
                            className="inline-flex cursor-pointer items-center gap-1 rounded-chip border border-red-300 bg-white px-1.5 py-0.5 font-sans text-red-700 dark:border-red-800 dark:bg-zinc-900 dark:text-red-400"
                            title={t("export.exportThisCorrupt")}
                          >
                            <input type="checkbox" data-testid="force-toggle" checked={r.forced} onChange={(e) => onForce(r.track_id, e.target.checked)} />
                            {t("export.force2")}
                          </label>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            );
          })}
          {rows.length === 0 && (
            <tbody>
              <tr>
                <td colSpan={4} className="px-2 py-4 text-center text-zinc-500 dark:text-zinc-400">
                  {t("export.noRows")}
                </td>
              </tr>
            </tbody>
          )}
        </table>
        {rows.length > limit && (
          <Button className="m-2" onClick={() => setLimit(limit + 500)}>
            {t("export.showMoreRows", { n: Math.min(500, rows.length - limit), hidden: rows.length - limit })}
          </Button>
        )}
      </div>}
    </div>
  );
}

// ------------------------------------------------------------------ section 1: profile and albums

function AlbumChoiceRow({ a, showSource, checked, suffix, onToggle, onEditFolder, onNotes }: {
  onNotes?: () => void;
  a: AlbumSummary; showSource: boolean; checked: boolean; suffix?: string; onToggle: () => void; onEditFolder: () => void;
}) {
  const t = useT();
  const editLabel = t(suffix ? "export.editionControlSet" : "export.editionControl");
  return (
    <li className="flex flex-wrap items-center justify-end max-md:pb-2">
      <label className="flex min-w-0 flex-1 basis-full cursor-pointer flex-wrap items-center gap-x-3 gap-y-2 px-3 py-1.5 md:basis-auto text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/50" data-testid="export-album-row">
        <input type="checkbox" checked={checked} onChange={onToggle} />
        <span className="min-w-0 flex-1 basis-40 truncate">
          <span className="font-medium">{albumTitle(a)}</span> <span className="text-zinc-500 dark:text-zinc-400">— {a.artist ?? "?"}</span>
          {showSource && <span className="block whitespace-normal break-all text-xs text-zinc-500 dark:text-zinc-400">{a.folder_rel}</span>}
        </span>
        <span className="whitespace-nowrap text-right text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{t("count.track", { n: a.track_count })}</span>
        <SourceBadge kind={a.source_kind} summary={a.source_summary} compact />
        {/* the pill opens the album's items with their one-click fixes; a click on it must not toggle the row */}
        <span
          className="min-w-0 max-w-full [&_.badge]:whitespace-normal"
          data-testid="export-album-badges"
          onClick={(e) => {
            if (e.currentTarget.contains(e.target as Node)) e.preventDefault();
          }}
        >
          <AlbumStatus album={a} density="cell" />
        </span>
      </label>
      {onNotes && <button type="button" disabled={!checked} className="link mr-3 shrink-0 text-xs disabled:opacity-40"
        aria-label={t("notes.title", { album: albumTitle(a) })} onClick={onNotes}>
        {t(a.has_liner_notes ? "notes.edit" : "notes.add")}
      </button>}
      <button
        type="button"
        className="link mr-3 shrink-0 text-xs disabled:opacity-40"
        disabled={!checked}
        title={suffix}
        aria-label={`${editLabel} · ${albumTitle(a)} · ${a.folder_rel}`}
        data-testid="edit-album-folder"
        onClick={onEditFolder}
      >
        {editLabel}
      </button>
    </li>
  );
}

/** «1 album bloccato · 2 da decidere» for the selected albums (the same tiers as the album status). */
function SelectionSummary({ albums }: { albums: AlbumSummary[] }) {
  const t = useT();
  const models = albums.map(albumStatus);
  const blocked = models.filter((m) => m.level === "block").length;
  const decide = models.filter((m) => m.level === "decision").length;
  const pending = models.filter((m) => m.level === "pending").length;
  const bits: { text: string; tone: "warn" | "error" }[] = [];
  if (blocked > 0) bits.push({ text: t("export.blockedAlbumsN", { n: blocked }), tone: "error" });
  if (decide > 0) bits.push({ text: t("status.decide", { n: decide }), tone: "warn" });
  if (pending > 0) bits.push({ text: t("export.rulesPendingN", { n: pending }), tone: "warn" });
  return (
    <p className="flex flex-wrap items-center gap-x-2 text-sm" data-testid="selection-summary">
      {albums.length === 0 ? (
        <span className="text-zinc-600 dark:text-zinc-400">{t("export.emptySelection")}</span>
      ) : bits.length === 0 ? (
        <span className="text-green-700 dark:text-green-400">
          <Check size={14} aria-hidden className="mr-1 inline" />
          {t("export.noProblemsFound")}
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

function Setup({ workspaceId, search, onStarted, onShowReport, savedAlbums }: { savedAlbums?: number[]; workspaceId: number | undefined; search: ExportAlbumSearch; onStarted: (id: number) => void; /** set when the report of the last run can be shown instead */ onShowReport?: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const router = useRouter();
  const location = useLocation();
  const locationKey = location.state.__TSR_key;
  const [restored] = useState(() => exportReturnForSetup(workspaceId, locationKey, location.state.exportResumeKey));
  const shared = location.state.sharedReview;
  const inputs = !restored && shared?.kind === "export" && shared.workspace === workspaceId ? shared.inputs : undefined;
  const sharedKey = useRef(inputs ? shared?.key : undefined);
  const albumList = useRef<HTMLUListElement>(null);
  const pageRestored = useRef(false);
  const listRestored = useRef(false);
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const allTracks = useQuery({ queryKey: ["all-tracks"], queryFn: api.allTracks, enabled: wsLoaded });
  const [tagsOf, setTagsOf] = useState<TagsSelection | null>(null);
  const tagsOpener = useRef<HTMLButtonElement>(null);
  const [profileId, setProfileId] = useExportProfileChoice();
  const [dests, setDests] = useState<Record<Destination, boolean> | null>(null);
  const previewScope = JSON.stringify([workspaceId, search.only, search.exclude, search.selection]);
  const [selected, setSelected] = useState<Set<number> | null>(() =>
    restored ? new Set(restored.selected) : inputs ? (inputs.album_ids ? new Set(inputs.album_ids) : null) : savedAlbums ? new Set(savedAlbums) : null);
  const [customSuffixes, setAlbumSuffixes] = useState(() => inputs?.album_folder_suffixes ?? readExportSuffixes(workspaceId));
  const [notesAlbum, setNotesAlbum] = useState<AlbumSummary | null>(null);
  const [editingFolder, setEditingFolder] = useState<number | null>(null);
  const [plan, setPlan] = useState<ExportPlan | null>(null);
  const [previewStatus, setPreviewStatus] = useState<PreviewStatus | null>(null);
  // how to treat files already at the destination: «skip» is preselected (the safe answer)
  const [conflict, setConflict] = useState<"skip" | "overwrite">(restored?.conflict ?? "skip");
  const [confirmOverwrite, setConfirmOverwrite] = useState<ExportPlan | null>(null);
  // corrupt tracks the user chose to export anyway (sent as force_tracks)
  const [forced, setForced] = useState<Set<number>>(() => new Set(restored?.forced));
  const [forceAsk, setForceAsk] = useState<number[] | null>(null);
  const [pipeAlbum, setPipeAlbum] = useState<number | null>(null);
  const showRef = useRef<ShowRows>(null);
  const showRows = (selection?: PreviewSelection) => {
    setRowsOpen(true);
    showRef.current?.(selection);
  };
  const [rowsOpen, setRowsOpen] = useState(restored?.rowsOpen ?? false);
  // bumped when something outside the form changes what the plan would be (undo / redo, pipeline, a fix)
  const [tick, setTick] = useState(0);

  const [choices, saveChoices] = usePersistentState<Record<number, { profileId: number; destinations: Record<Destination, boolean> }>>("flacflow.workspaceOutputs", {});
  const [initial] = useState(() => inputs ? {
    profileId: inputs.profile_id,
    destinations: Object.fromEntries(DESTINATIONS.map(d => [d, inputs.destinations.includes(d)])) as Record<Destination, boolean>,
  } : restored ?? (workspaceId != null ? choices[workspaceId] : undefined));
  const [chosenProfile, setChosenProfile] = useState(initial?.profileId ?? profileId);
  const profile = profiles.data?.find((p) => p.id === chosenProfile) ?? profiles.data?.[0];
  const previousProfile = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (!profile || previousProfile.current === profile.id) return;
    const resume = previousProfile.current === undefined && initial?.profileId === profile.id;
    previousProfile.current = profile.id;
    setDests(resume ? initial.destinations : { flac: profile.flac.enabled, mp3: profile.mp3.enabled, opus: profile.opus?.enabled ?? false, flac_lite: profile.flac_lite?.enabled ?? false });
    setPlan(null);
  }, [profile?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!inputs && workspaceId != null && profile && dests && previousProfile.current === profile.id && (chosenProfile == null || chosenProfile === profile.id)) {
      saveChoices({ ...choices, [workspaceId]: { profileId: profile.id, destinations: dests } });
    }
  }, [dests]);
  // an undo / redo changes the tags the plan was computed from: compute it again
  useEffect(() => {
    const again = () => setTick((n) => n + 1);
    window.addEventListener(HISTORY_EVENT, again);
    return () => window.removeEventListener(HISTORY_EVENT, again);
  }, []);
  // An empty or expired scope stays empty, including after reload or a workspace change.
  const scopedIds = useMemo(() => {
    if (search.selection === undefined) return null;
    const match = /^([1-9]\d*):([1-9]\d*(?:,[1-9]\d*)*)$/.exec(search.selection);
    if (!match || match[1] !== String(workspaceId)) return new Set<number>();
    return new Set(match[2]!.split(",").map(Number));
  }, [search.selection, workspaceId]);
  const scopedWorkspaceId = scopedIds ? workspaceId : inputs?.workspace_id;
  const scope = (albums.data ?? []).filter((a) => !scopedIds || scopedIds.has(a.id));
  const list = scope.filter((a) => !a.version_status);
  const albumSuffixes: Record<number, string> = { ...Object.fromEntries(list.flatMap(a =>
    a.purchase_choice?.action === "both" ? [[a.id, a.purchase_choice.suffix]] : [])), ...customSuffixes };
  const skipped = list.filter(a => a.purchase_choice?.action === "skip");
  const allIds = list.map((a) => a.id);
  const excluded = useMemo(() => new Set((search.exclude ?? "").split(",").map(Number)), [search.exclude]);
  // ?only=<id> (from the album page): that album alone; else every album but the excluded ones
  const only = search.only ? Number(search.only) : null;
  const setAside = scope.filter((a) => a.version_status === "excluded" && (only === null || only === a.id));
  const sel = new Set(selected
    ? allIds.filter((id) => selected.has(id))
    : only !== null ? allIds.filter((id) => id === only) : allIds.filter((id) => !excluded.has(id) && !skipped.some(a => a.id === id)));
  const activeDests = DESTINATIONS.filter((d) => dests?.[d]);
  const intlOff = hasAnyIntl((allTracks.data?.tracks ?? []).filter((track) => sel.has(track.album_id)))
    ? activeDests.filter((d) => profile?.[d]?.intl_titles === "off")
    : [];
  // destination check (DESIGN 14.3): ask for it again whenever the profile, its template or the
  // destinations change (the server starts a job only when something really changed)
  const checkKey = profile && (!scopedIds || allIds.length > 0) ? JSON.stringify([profile.id, profile.flac, profile.mp3, profile.opus, profile.flac_lite, activeDests]) : "";
  useEffect(() => {
    if (!checkKey || !profile || activeDests.length === 0) return;
    api
      .destCheckEnsure(profile.id, activeDests)
      .then(() => qc.invalidateQueries({ queryKey: ["dest-check"] }))
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [checkKey]);

  const selectedSuffixes = Object.fromEntries(Object.entries(albumSuffixes).filter(([id]) => sel.has(Number(id))));
  const previewInput = profile && activeDests.length > 0 && sel.size > 0 && albums.isSuccess ? {
    workspace_id: scopedWorkspaceId,
    profile_id: profile.id,
    destinations: activeDests,
    album_ids: !scopedIds && sel.size === (albums.data?.length ?? 0) ? null : [...sel].sort((x, y) => x - y),
    force_tracks: [...forced].sort((x, y) => x - y),
    album_folder_suffixes: selectedSuffixes,
  } : null;
  const suffixMetadata = (albums.data ?? []).filter((a) => selectedSuffixes[a.id])
    .map((a) => [a.id, a.provider_name, a.folder_rel]);
  const inputKey = previewInput && JSON.stringify([
    previewInput, checkKey, [...sel].sort((x, y) => x - y), tick,
    suffixMetadata, suffixMetadata.length > 0 ? allTracks.dataUpdatedAt : null,
  ]);
  // The key describes the payload and all external inputs that require a new preview.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const request = useMemo(() => previewInput, [inputKey]);
  const previewAttempt = useRef(0);
  const connection = useRef<AbortController | null>(null);
  const computePreview = useCallback(async (input: PreviewInput) => {
    const attempt = ++previewAttempt.current;
    setPreviewStatus({ input, status: "loading" });
    try {
      connection.current?.abort();
      const controller = new AbortController();
      connection.current = controller;
      const key = sharedKey.current ?? previewId("export", previewScope, input.album_ids);
      sharedKey.current = undefined;
      const next = await readPreview(() => api.exportPlan(input, key), controller.signal);
      if (attempt !== previewAttempt.current) return;
      setPlan(next);
      setPreviewStatus({ input, status: "ready" });
    } catch (error) {
      if (attempt !== previewAttempt.current) return;
      setPreviewStatus({ input, status: "failed", error: errMsg(error) });
    }
  }, [previewScope]);
  useLayoutEffect(() => {
    if (!request) return;
    const id = window.setTimeout(() => void computePreview(request), 350);
    return () => {
      window.clearTimeout(id);
      previewAttempt.current++;
      connection.current?.abort();
    };
  }, [computePreview, request]);
  const currentPreview = previewStatus?.input === request ? previewStatus : null;
  const recompute = () => {
    if (request) void computePreview(request);
  };
  const fresh = currentPreview?.status === "ready";
  const preview = useMemo(() => {
    const rows = plan ? previewRows(plan, conflict, t) : [];
    return { rows, ...summarize(rows) };
  }, [plan, conflict, t]);
  const planToken = plan?.token;
  const planProfileId = plan?.profile_id;
  const openTags = tagsOf && tagsOf.token === planToken && tagsOf.profileId === planProfileId && (tagsOf.side === "source" || fresh)
    ? tagsOf
    : null;
  const tagsRequest = openTags?.side === "destination" && fresh && request
    ? { ...request, token: openTags.token, track_id: openTags.item.track_id, destination: openTags.item.destination }
    : null;
  const destinationTags = useQuery({
    queryKey: ["export-plan-tags", workspaceId, tagsRequest?.profile_id, tagsRequest?.token, tagsRequest?.track_id, tagsRequest?.destination],
    queryFn: ({ signal }) => api.exportPlanTags(tagsRequest!, signal),
    enabled: !!tagsRequest,
    gcTime: 0,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const sourceTrack = openTags?.side === "source" ? allTracks.data?.tracks.find((track) => track.id === openTags.item.track_id) : undefined;
  useEffect(() => {
    setTagsOf((selection) => {
      if (selection?.token !== planToken || selection?.profileId !== planProfileId || (selection?.side === "destination" && !fresh)) return null;
      return selection;
    });
  }, [planToken, planProfileId, fresh]);

  const closeTags = () => {
    setTagsOf(null);
    if (tagsOpener.current?.isConnected) tagsOpener.current.focus({ preventScroll: true });
    tagsOpener.current = null;
  };
  const selectTags = (side: TrackTagsSide, item: TagsItem, opener: HTMLButtonElement) => {
    if (!plan || (side === "destination" && !fresh)) return;
    if (showsTags(openTags, side, item)) {
      closeTags();
      return;
    }
    tagsOpener.current = opener;
    setTagsOf({ item, side, token: plan.token, profileId: plan.profile_id });
  };

  // Setup owns the absolute scroll position. Browser anchoring would subtract
  // the temporary jobs bar height when it disappears during navigation.
  useLayoutEffect(() => {
    const root = document.documentElement;
    const previous = root.style.overflowAnchor;
    root.style.overflowAnchor = "none";
    return () => { root.style.overflowAnchor = previous; };
  }, []);

  // Capture before the album route replaces the page, including links inside
  // the status popover. The preview and its token are always computed anew.
  useLayoutEffect(() => router.subscribe("onBeforeNavigate", ({ fromLocation, toLocation }) => {
    const album = /^\/album\/(\d+)$/.exec(toLocation.pathname);
    const albumKey = toLocation.state.__TSR_key;
    if (fromLocation?.pathname !== "/export" || !album || !albumKey || !locationKey || workspaceId === undefined || !profile || !dests) return;
    rememberExportReturn({
      workspaceId, exportKey: locationKey, albumKey, albumId: Number(album[1]),
      search,
      profileId: profile.id, destinations: dests, selected: [...sel], forced: [...forced], conflict, rowsOpen,
      pageScroll: window.scrollY, listScroll: albumList.current?.scrollTop ?? 0,
    });
  }), [router, workspaceId, locationKey, search, profile, dests, sel, forced, conflict, rowsOpen]);

  useLayoutEffect(() => {
    if (!restored || listRestored.current || !albumList.current || !albums.isSuccess) return;
    albumList.current.scrollTop = restored.listScroll;
    listRestored.current = true;
  });
  useLayoutEffect(() => {
    if (!restored || pageRestored.current || !albums.isSuccess || !profile || !dests) return;
    if (request && !fresh && currentPreview?.status !== "failed") return;
    const header = document.querySelector(".ff-header");
    let height = header?.getBoundingClientRect().height;
    let frame = requestAnimationFrame(restore);
    function restore() {
      const current = header?.getBoundingClientRect().height;
      if (current !== height) {
        height = current;
        frame = requestAnimationFrame(restore);
        return;
      }
      window.scrollTo({ top: restored!.pageScroll, behavior: "instant" });
      pageRestored.current = true;
    }
    return () => cancelAnimationFrame(frame);
  }, [restored, albums.isSuccess, profile, dests, request, fresh, currentPreview?.status]);
  const fix = useMutation({
    mutationFn: (albumId: number) => api.fixAlbumArtist(albumId),
    onSuccess: (r) => {
      toastUndoable(qc, r, t("export.albumartistSetOn"), t("export.albumartistRestored"));
      void qc.invalidateQueries();
      setTick((n) => n + 1);
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const start = useMutation({
    mutationFn: (current: ExportPlan) =>
      api.startExport({
        workspace_id: scopedWorkspaceId,
        profile_id: current.profile_id,
        destinations: current.destinations,
        album_ids: current.album_ids,
        token: current.token,
        conflict: current.existing_count > 0 ? conflict : null,
        force_tracks: [...forced],
        album_folder_suffixes: current.album_folder_suffixes,
      }),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ["export-runs"] });
      onStarted(r.id);
    },
    onError: (e) => {
      toast(errMsg(e), "error");
      setTick((n) => n + 1);
    },
  });

  if (!profiles.data || !albums.data) return <QueryState of={[profiles, albums]} />;
  if (scopedIds && allIds.length === 0)
    return (
      <EmptyState title={t("export.selectionUnavailable")} action={<Link to="/" className="btn">{t("common.workspace")}</Link>}>
        {t("export.chooseSelectionAgain")}
      </EmptyState>
    );
  if (!profile)
    return (
      <EmptyState title={t("export.noExportProfile")} action={<Link to="/settings" search={{ tab: "export", section: "profiles" }} className="btn">{t("export.createAProfile")}</Link>}>
        {t("export.aProfileDefines")}
      </EmptyState>
    );
  const toggleAlbum = (id: number) => {
    const n = new Set(sel);
    if (n.has(id)) n.delete(id);
    else n.add(id);
    setSelected(n);
  };
  const setForce = (trackIds: number[], on: boolean) => {
    const n = new Set(forced);
    for (const id of trackIds) {
      if (on) n.add(id);
      else n.delete(id);
    }
    setForced(n); // the plan token depends on the forced set: the preview follows
  };
  const missingAlbums = scopedIds ? scopedIds.size - scope.length : 0;
  const titleCounts = new Map<string, number>();
  const titleKey = (a: AlbumSummary) => albumTitle(a).normalize("NFKC").trim().toLowerCase();
  for (const album of list) {
    const key = titleKey(album);
    titleCounts.set(key, (titleCounts.get(key) ?? 0) + 1);
  }
  const folderAlbum = list.find((a) => a.id === editingFolder);
  const applySuffix = (albumId: number, value: string) => {
    const next = { ...customSuffixes };
    if (value) next[albumId] = value;
    else delete next[albumId];
    setAlbumSuffixes(next);
    saveExportSuffixes(workspaceId, next);
    setEditingFolder(null);
  };
  /** «Esegui pipeline…» from the plan: the dialog runs it with the effective provider and assigns it on Apply */
  const runPipelineFor = (albumId: number) => setPipeAlbum(albumId);
  const selectedAlbums = list.filter((a) => sel.has(a.id));
  const excludeAlbums = (ids: number[]) => setSelected(new Set([...sel].filter((id) => !ids.includes(id))));
  const canStart = !!plan && fresh && plan.ok && plan.items.length > 0 && !start.isPending;
  const overwriteCurrent = canStart && confirmOverwrite !== null && confirmOverwrite === plan && conflict === "overwrite";
  const existingAudio = preview.existingAudio;
  const existingAccessories = (plan?.existing_count ?? 0) - existingAudio;
  const audioToSkip = conflict === "skip" ? existingAudio : 0;
  const groups = plan ? groupPlanErrors(plan, list) : [];
  const blockedIds = [...new Set(groups.map((g) => g.albumId))];
  const decisionWarns = plan ? planWarnings(plan, "decision") : [];
  const noteWarns = plan ? planWarnings(plan, "note") : [];
  const hasPresent = !!plan && (plan.existing_count > 0 || plan.warnings.some((w) => typeof w === "object" && !!w && w.code === "destcheck.already_present"));
  const dupNotes = !!plan && plan.warnings.some((w) => typeof w === "object" && !!w && w.code === "destcheck.duplicate");
  const nNotes = noteWarns.length + (plan?.notes.length ?? 0) + (dupNotes ? 1 : 0);

  return (
    <DestLabelCtx.Provider value={plan?.labels ?? { opus: destLabel("opus", undefined, profile.opus) }}>
    <div className="space-y-4">
      {onShowReport && (
        <p className="text-sm text-zinc-600 dark:text-zinc-400" data-testid="export-changed-note">
          {t("export.changedSinceReport")}{" "}
          <button type="button" className="link" onClick={onShowReport} data-testid="show-last-report">
            {t("export.showLastReport")}
          </button>
        </p>
      )}
      {missingAlbums > 0 && (
        <Alert tone="warn" data-testid="export-selection-missing">{t("export.selectionMissing", { n: missingAlbums })}</Alert>
      )}
      {scope.some((album) => album.version_status === "pending" && (only === null || only === album.id)) && (
        <Alert tone="warn" data-testid="export-version-review">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("versions.reviewHelp")}</span>
            <Link to="/" search={{ view: "review" }} className="btn btn-sm">{t("workspaceReview.tab")}</Link>
          </div>
        </Alert>
      )}
      {setAside.length > 0 && (
        <Alert tone="info">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span>{t("versions.excludedNotice", { n: setAside.length })}</span>
            {albumsByArtist(setAside).map((album) => (
              <Link key={album.id} to="/album/$albumId" params={{ albumId: String(album.id) }} className="link" title={album.folder_rel}>
                {albumTitle(album)}
              </Link>
            ))}
          </div>
        </Alert>
      )}
      {skipped.length > 0 && <Alert tone="info">{t("purchase.skipped")} {skipped.map(albumTitle).join(", ")}</Alert>}
      {initial && chosenProfile !== profile.id && <Alert tone="warn">{t("sessions.missingProfile")}</Alert>}
      <Section title={t("export.profileAndAlbums")} subtitle={t("export.chooseTheExport")} testId="export-step-1">
        <div className="flex flex-wrap items-end gap-4">
          <Field label={t("common.exportProfile")}>
            <select className="select" value={profile.id} onChange={(e) => {
              const id = Number(e.target.value);
              setChosenProfile(id);
              setProfileId(id);
            }}>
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
                onChange={(e) => setDests({ ...(dests as Record<Destination, boolean>), [d]: e.target.checked })}
              />
              {destLabel(d, undefined, profile.opus)}
            </label>
          ))}
          <Link to="/settings" search={{ tab: "export", section: "profiles" }} className="link pb-1.5 text-sm">
            {t("export.editProfiles")}
          </Link>
        </div>
        {intlOff.length > 0 && (
          <p className="text-xs text-zinc-600 dark:text-zinc-300" data-testid="intl-off-hint">
            {t("export.intlOffHint", { dest: intlOff.map((d) => destLabel(d, undefined, profile.opus)).join(", ") })}
          </p>
        )}
        <div className="space-y-2">
          <div className="flex items-center gap-3 text-sm">
            <span className="font-medium">
              {t("export.albumsSelectedOf", { n: sel.size, total: allIds.length })}
            </span>
            <button className="link" onClick={() => setSelected(new Set(allIds))}>
              {t("common.all")}
            </button>
            <button className="link" onClick={() => setSelected(new Set())}>
              {t("export.none")}
            </button>
          </div>
          <SelectionSummary albums={selectedAlbums} />
          <ul ref={albumList} className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded-control border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800" data-testid="album-select">
            {albumsByArtist(list).map((a) => (
              <AlbumChoiceRow key={a.id} a={a} showSource={(titleCounts.get(titleKey(a)) ?? 0) > 1} checked={sel.has(a.id)} suffix={albumSuffixes[a.id]} onToggle={() => toggleAlbum(a.id)} onEditFolder={() => setEditingFolder(a.id)} onNotes={activeDests.includes("flac") ? () => setNotesAlbum(a) : undefined} />
            ))}
          </ul>
        </div>
      </Section>

      <Section
        title={t("export.previewAndStart")}
        subtitle={t("export.computeWhatWould")}
        testId="export-step-2"
        actions={
          <button className="link text-sm" disabled={!currentPreview || currentPreview.status === "loading"} onClick={recompute} data-testid="recompute">
            {currentPreview?.status === "failed" ? t("common.retry") : t("export.recomputePreview")}
          </button>
        }
      >
        {/* the summary and the start button, side by side: nothing else to press */}
        <div className="flex flex-wrap items-center gap-3 rounded-control border border-zinc-200 border-s-4 border-s-indigo-500 p-3 dark:border-zinc-700 dark:border-s-indigo-400" data-testid="export-summary">
          <div className="min-w-0 flex-[1_1_16rem] space-y-0.5 text-sm">
            {!request ? (
              <span className="text-zinc-500 dark:text-zinc-400">{t("export.noPreviewChoose")}</span>
            ) : currentPreview?.status === "failed" ? (
              <Alert tone="error" title={t("export.previewFailed")} data-testid="plan-failed">
                {currentPreview.error}
              </Alert>
            ) : currentPreview?.status === "loading" ? (
              <span className="flex items-center gap-2 text-zinc-500 dark:text-zinc-400" data-testid="plan-computing" role="status">
                <Spinner /> {t("export.computingThePreview")}
              </span>
            ) : fresh && plan && plan.ok && !plan.items.length ? (
              <Alert tone="warn" title={t("be.export.no_audio")} />
            ) : !fresh || !plan ? (
              <span className="text-zinc-500 dark:text-zinc-400" data-testid="plan-waiting">{t("export.previewWaiting")}</span>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1" data-testid="plan-header">
                  <span className="text-base tabular-nums" data-testid="plan-workload">
                    <strong>{t("export.plannedAudioN", { n: plan.item_count })}</strong>
                    {plan.ok && ` · ${t("export.audioToWriteN", { n: plan.item_count - audioToSkip })}`}
                    {audioToSkip > 0 && plan.ok && ` · ${t("export.audioToSkipN", { n: audioToSkip })}`}
                  </span>
                  {plan.tiers.block > 0 ? (
                    <span className="font-medium text-red-700 dark:text-red-400" data-testid="plan-errors">
                      {blockedIds.length > 0 ? t("export.blockedAlbumsN", { n: blockedIds.length }) : t("export.blockingErrorsN", { n: plan.tiers.block })}
                    </span>
                  ) : (
                    <span className="text-green-700 dark:text-green-400">
                      <Check size={14} aria-hidden className="mr-1 inline" />
                      {t("export.noErrors")}
                    </span>
                  )}
                  {plan.tiers.decision > 0 && (
                    <span className="font-medium text-amber-700 dark:text-amber-400" data-testid="plan-decisions">
                      <AlertTriangle size={14} aria-hidden className="mr-1 inline" />
                      {t("status.decide", { n: plan.tiers.decision })}
                    </span>
                  )}
                </div>
                {!plan.ok && <div className="text-zinc-500 dark:text-zinc-400">{t("export.fixTheBlocking")}</div>}
              </>
            )}
          </div>
          {fresh && blockedIds.length > 0 && blockedIds.length < sel.size && (
            <Button data-testid="export-without-blocked" onClick={() => excludeAlbums(blockedIds)}>
              {t("export.exportWithoutBlocked")}
            </Button>
          )}
          <Button
            variant="primary"
            icon={Play}
            disabled={!canStart}
            data-testid="start-export"
            onClick={() => {
              if (!plan || !canStart) return;
              if (hasPresent && conflict === "overwrite") setConfirmOverwrite(plan);
              else start.mutate(plan);
            }}
          >
            {start.isPending ? t("export.starting") : t("export.startExport")}
          </Button>
        </div>

        {plan && (
          <div className={`space-y-3 ${fresh ? "" : "opacity-60"}`} data-testid="plan">
            {!fresh && <p className="text-sm font-medium" data-testid="plan-previous">{t("export.previousPreview")}</p>}
            <ExportSpace plan={plan} policy={conflict} groups={preview.groups} fresh={fresh} onShow={showRows} />

            {Object.keys(plan.edition_folders).length > 0 && (
              <div className="space-y-1 text-sm" data-testid="edition-folders">
                <p className="font-medium">{t("export.editionFolders")}</p>
                <ul className="space-y-1">
                  {Object.entries(plan.edition_folders).map(([id, folders]) => (
                    <li key={id}>
                      <div>{plan.albums[id]} · {list.find((a) => a.id === Number(id))?.folder_rel}</div>
                      <ul className="space-y-0.5">
                        {plan.destinations.flatMap((d) => (folders[d] ?? []).map((folder) => (
                          <li key={d + folder}>
                            <Badge className="mr-2">{destLabel(d, plan.labels)}</Badge>
                            <code className="break-all">{folder}</code>
                          </li>
                        )))}
                      </ul>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <ExtrasSummary plan={plan} />

            {/* tier 1: blocks the export (red) */}
            {plan.errors.map((e, i) => (
              <Alert key={i} tone="error">
                {t.msg(e)}
              </Alert>
            ))}
            {groups.length > 0 && (
              <ErrorGroups groups={groups} albums={list} onRunPipeline={runPipelineFor} onForce={(ids) => setForceAsk(ids)} onExclude={excludeAlbums} onShowRows={() => showRows()} onEditFolder={setEditingFolder} />
            )}

            {/* tier 2: needs a decision (amber, always open, one-click fix) */}
            {(plan.splits.length > 0 || hasPresent || decisionWarns.length > 0) && (
              <div className="space-y-3 rounded-control border border-amber-400 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-950/30" data-testid="plan-decision-block">
                <div className="font-semibold text-amber-800 dark:text-amber-300">
                  <AlertTriangle size={16} aria-hidden className="mr-1 inline" />
                  {t("status.decide", { n: plan.tiers.decision })}
                </div>
                {plan.splits.length > 0 && (
                  <div className="space-y-3" data-testid="plan-splits">
                    <SplitWarnings plan={plan} fix={{ pending: fix.isPending, run: (id) => fix.mutate(id) }} />
                  </div>
                )}
                {hasPresent && (
                  <fieldset className="space-y-2 text-amber-900 dark:text-amber-200" data-testid="plan-conflicts">
                    <legend className="font-medium">
                      {plan.existing_count > 0 ? t("export.existingAtDestination", { n: plan.existing_count }) : t("export.alreadyAtDestination")}
                    </legend>
                    {existingAccessories > 0 && <p>{t("export.existingAccessoriesN", { n: existingAccessories })}</p>}
                    <DestCheckWarnings plan={plan} kind="present" />
                    {fresh && request && existingAudio > 0 && <ConflictAnalysis key={plan.token} input={request} token={plan.token} count={existingAudio} />}
                    {plan.existing_count > 0 && (
                      <div>
                        <label className="mr-6 inline-flex items-center gap-2">
                          <input type="radio" name="conflict" checked={conflict === "skip"} onChange={() => setConflict("skip")} /> {t("export.skipExistingFiles")}
                        </label>
                        <label className="inline-flex items-center gap-2">
                          <input type="radio" name="conflict" checked={conflict === "overwrite"} onChange={() => setConflict("overwrite")} /> {t("common.overwrite")}
                        </label>
                      </div>
                    )}
                  </fieldset>
                )}
                {decisionWarns.length > 0 && (
                  <ul className="space-y-0.5 text-amber-800 dark:text-amber-300" data-testid="plan-warnings">
                    {decisionWarns.map((w, i) => (
                      <li key={i} className="flex flex-wrap items-center gap-1">
                        <AlertTriangle size={14} aria-hidden className="shrink-0" />
                        {typeof w === "object" && w?.code === "plan.previous_intl_path" && Array.isArray(w.params?.files) ? (
                          <details className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                            <summary className="cursor-pointer">{t.msg(w)}</summary>
                            <ul className="mt-1 space-y-2 font-mono text-xs">
                              {w.params.files.map(({ old, new: next }) => (
                                <li key={next}>{old} → {next}</li>
                              ))}
                            </ul>
                          </details>
                        ) : t.msg(w)}
                        {typeof w === "object" && w?.code === "plan.folder_cover" && (
                          <Link className="link" to="/album/$albumId" params={{ albumId: String(w.params?.album_id) }} search={{ review: "folder-cover" }}>
                            {t("export.chooseCover")}
                          </Link>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {/* lossy sources: where they go and where they are skipped (never re-encoded, DESIGN 18.15) */}
            {Object.keys(plan.lossy_albums ?? {}).length > 0 && (
              <div className="space-y-1 rounded-control border border-zinc-200 p-3 text-sm dark:border-zinc-700" data-testid="plan-lossy">
                <p className="font-medium text-zinc-700 dark:text-zinc-300">{t("export.lossyHeading")}</p>
                <ul className="space-y-1">
                  {Object.entries(plan.lossy_albums).map(([id, info]) => {
                    const names = (ds: Destination[]) => ds.map((d) => t.msg(plan.labels[d])).join(", ");
                    return (
                      <li key={id} className="flex flex-wrap items-center gap-x-2 gap-y-0.5" data-testid="plan-lossy-album">
                        <span className="font-medium">{plan.albums[id] ?? t("common.album")}</span>
                        <SourceBadge kind={info.kind} summary={info.summary} />
                        <span className="text-zinc-600 dark:text-zinc-400">
                          {t("export.lossyWritten", { list: info.exported.length > 0 ? names(info.exported) : t("export.lossyNowhere") })}
                          {info.skipped.length > 0 && ` · ${t("export.lossySkipped", { list: names(info.skipped) })}`}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}

            {/* tier 3: notes (neutral, collapsed, never counted) */}
            {nNotes > 0 && (
              <details className="rounded-control border border-zinc-200 p-3 text-sm dark:border-zinc-700" data-testid="plan-notes">
                <summary className="cursor-pointer font-medium text-zinc-700 dark:text-zinc-300">
                  <Info size={16} aria-hidden className="mr-1 inline" />
                  {t("status.notes", { n: nNotes })}
                </summary>
                <ul className="mt-2 space-y-0.5 text-zinc-700 dark:text-zinc-300">
                  {noteWarns.map((w, i) => (
                    <li key={`w${i}`}>{t.msg(w)}</li>
                  ))}
                  {plan.notes.map((n, i) => (
                    <li key={`n${i}`}>{t.msg(n)}</li>
                  ))}
                </ul>
                <div className="mt-1">
                  <DestCheckWarnings plan={plan} kind="duplicate" />
                </div>
              </details>
            )}

            {fresh && request && <ExportAudit key={plan.token} input={{ ...request, workspace_id: workspaceId }} plan={plan}
              onPreview={(albumId, destination) => {
                setSelected(new Set([albumId]));
                setDests({ flac: destination === "flac", mp3: destination === "mp3", opus: false, flac_lite: false });
                setForced(new Set());
                setConflict("skip");
                setRowsOpen(true);
                setTick((n) => n + 1);
              }} />}
            <details open={rowsOpen} onToggle={(e) => setRowsOpen((e.currentTarget as HTMLDetailsElement).open)} data-testid="plan-rows">
              <summary className="cursor-pointer text-sm font-medium">{t("export.fileDetailsN", { n: preview.rows.length })}</summary>
              <div className="mt-2">
                <p className="mb-2 text-sm text-zinc-500 dark:text-zinc-400">{t("listen.help")}</p>
                <PlanTable
                  listenInput={fresh && request ? request : null}
                  plan={plan}
                  albumNames={plan.albums}
                  onForce={(id, on) => (on ? setForceAsk([id]) : setForce([id], false))}
                  onOpenTags={selectTags}
                  openTags={openTags}
                  showRef={showRef}
                  allRows={preview.rows}
                  initialFilter={preview.errors ? "errors" : "all"}
                />
              </div>
            </details>
          </div>
        )}
      </Section>

      {notesAlbum && <LinerNotes album={notesAlbum}
        tags={(allTracks.data?.tracks ?? []).filter((tr) => tr.album_id === notesAlbum.id).map((tr) => tr.original_tags)} onClose={() => setNotesAlbum(null)}
        onSaved={() => { setNotesAlbum(null); setTick((n) => n + 1); }} />}
      {folderAlbum && (
        <AlbumFolderSuffix key={folderAlbum.id} album={folderAlbum} suffix={albumSuffixes[folderAlbum.id] ?? ""}
          onApply={(value) => applySuffix(folderAlbum.id, value)} onClose={() => setEditingFolder(null)} />
      )}
      {openTags && (
        <TrackTagsDrawer
          key={`${openTags.profileId}:${openTags.token}:${openTags.side}:${openTags.item.track_id}:${openTags.item.destination}`}
          side={openTags.side}
          label={openTags.side === "source" ? sourceTrack?.format_label : destLabel(openTags.item.destination, plan?.labels)}
          path={openTags.side === "source" ? openTags.item.src_rel : openTags.item.path}
          tags={openTags.side === "source" ? sourceTrack?.original_tags : destinationTags.data?.tags}
          loading={openTags.side === "source" ? allTracks.isPending : destinationTags.isPending}
          error={openTags.side === "source" ? allTracks.error?.message : destinationTags.error?.message}
          gainPending={openTags.side === "destination" && destinationTags.data?.gain_pending}
          usb={openTags.side === "destination" ? destinationTags.data?.usb : undefined}
          artistOutput={openTags.side === "destination" ? destinationTags.data : undefined}
          scrobble={openTags.side === "destination" ? destinationTags.data?.scrobble : undefined}
          onClose={closeTags}
        />
      )}
      <PipelineDialog
        request={pipeAlbum !== null ? { album_ids: [pipeAlbum] } : null}
        title={t("workspace.runRulesTitle", { name: list.find((a) => a.id === pipeAlbum)?.name ?? t("export.albumWord") })}
        onClose={() => setPipeAlbum(null)}
        onApplied={() => {
          toast(t("export.rulesAppliedRecomputing"));
          setTick((n) => n + 1);
        }}
      />
      <ConfirmDialog
        open={forceAsk !== null}
        title={forceAsk && forceAsk.length > 1 ? t("export.exportNCorrupt", { n: forceAsk.length }) : t("export.exportACorrupt")}
        message={t("export.theIntegrityCheck")}
        confirmLabel={t("export.forceTheExport")}
        danger
        onConfirm={() => {
          if (forceAsk !== null) setForce(forceAsk, true);
          setForceAsk(null);
        }}
        onCancel={() => setForceAsk(null)}
      />
      <ConfirmDialog
        open={overwriteCurrent}
        title={t("export.overwriteTheExisting")}
        message={t("export.overwriteMessage", { n: confirmOverwrite?.existing_count ?? 0 }) + " " +
          t("replace.space", { size: fmtSize(confirmOverwrite?.recovery_bytes ?? 0), days: confirmOverwrite?.recovery_days ?? 30 })}
        confirmLabel={t("export.overwriteAndExport")}
        danger
        onConfirm={() => {
          setConfirmOverwrite(null);
          if (overwriteCurrent && confirmOverwrite) start.mutate(confirmOverwrite);
        }}
        onCancel={() => setConfirmOverwrite(null)}
      />
    </div>
    </DestLabelCtx.Provider>
  );
}

// ------------------------------------------------------------------ run view

function AlbumRow({ a }: { a: RunAlbum }) {
  const complete = a.total > 0 && a.done === a.total;
  const tone = a.error || a.verify_failed ? "error" : a.cancelled ? "warn" : complete ? "ok" : "info";
  const t = useT();
  return (
    <li className="space-y-0.5 py-1.5">
      <div className="flex items-center gap-2 text-sm">
        <span className="min-w-0 flex-1 truncate">{a.name || `(${t("export.albumWord")})`}</span>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">
          {a.done}/{a.total}
        </span>
        {a.verify_failed > 0 && <Badge tone="error">{t("export.verificationsFailedN", { n: a.verify_failed })}</Badge>}
        {a.error > 0 && <Badge tone="error">{t("count.error", { n: a.error })}</Badge>}
      </div>
      <Progress size="sm" done={a.done} total={a.total} tone={tone} />
    </li>
  );
}

function RunView({ runId, onNew, onStarted }: { runId: number; onNew: () => void; onStarted: (id: number) => void }) {
  const t = useT();
  const qc = useQueryClient();
  const run = useQuery({
    queryKey: ["export-run", runId],
    queryFn: () => api.exportRun(runId),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });
  const cancel = useMutation({
    mutationFn: () => api.cancelExport(runId),
    onSettled: () => setConfirmStop(false),
  });
  const retry = useMutation({
    mutationFn: api.retryFailedExport,
    onSuccess: (next) => {
      void qc.invalidateQueries({ queryKey: ["export-runs"] });
      onStarted(next.id);
    },
  });
  const [showErrors, setShowErrors] = useState(true);
  const [albumsOpen, setAlbumsOpen] = useState<boolean | null>(null);
  const [confirmStop, setConfirmStop] = useState(false);
  const r = run.data;
  if (!r) return <QueryState of={[run]} />;
  const tot = r.totals;
  const running = r.status === "running";
  const cleaned = r.cleanup;
  const problems = tot.error > 0 || tot.verify_failed > 0;
  const success = r.status === "done" && !problems;
  const outcomeWarnings = r.status === "done" && !problems ? runOutcomeWarnings(r) : 0;
  const exportedSomething = tot.written + tot.verified + tot.skipped > 0;
  const allSkipped = success && tot.total > 0 && tot.skipped === tot.total;
  const albumsShown = albumsOpen ?? (running || problems || !success);
  const tone = problems || outcomeWarnings > 0 || r.status === "cancelled" || r.status === "interrupted" ? "warn" : success ? "ok" : "info";
  const counters: { key: string; node: React.ReactNode }[] = [
    { key: "files", node: <span>{t("export.doneOfTotalFiles", { done: tot.done, total: tot.total })} {running && fmtEta(r.eta_seconds)}</span> },
  ];
  if (tot.verified > 0 || running)
    counters.push({ key: "verified", node: <span className="text-green-700 dark:text-green-400" data-testid="count-verified">{t("export.verifiedN", { n: tot.verified })}</span> });
  if (tot.written > 0) counters.push({ key: "written", node: <span data-testid="count-written">{t("export.writtenUnverifiedN", { n: tot.written })}</span> });
  if (tot.verify_failed > 0)
    counters.push({ key: "vf", node: <span className="font-medium text-red-700 dark:text-red-400" data-testid="count-verify-failed">{t("export.verificationsFailedN", { n: tot.verify_failed })}</span> });
  const kinds = r.by_kind ?? {};
  const kindLabel: [string, MessageKey][] = [
    ["track", "count.track"],
    ["cover", "export.coversN"],
    ["extra", "export.extraFilesN"],
    ["manifest", "export.manifestsN"],
    ["checksum", "export.checksumsN"],
    ["lrc", "export.lrcsN"],
  ];
  if ((kinds.extra?.total ?? 0) > 0 || (kinds.manifest?.total ?? 0) > 0 || (kinds.checksum?.total ?? 0) > 0 || (kinds.lrc?.total ?? 0) > 0)
    counters.push({
      key: "kinds",
      node: (
        <span data-testid="count-kinds">
          {kindLabel
            .filter(([k]) => (kinds[k]?.total ?? 0) > 0)
            .map(([k, key]) => t(key, { n: kinds[k]!.total! }))
            .join(" · ")}
        </span>
      ),
    });
  if (tot.skipped > 0) counters.push({ key: "skipped", node: <span>{t("export.skippedN", { n: tot.skipped })}</span> });
  if (allSkipped) counters.push({ key: "all-skipped", node: <strong data-testid="run-no-writes">{t("export.noFilesWritten")}</strong> });
  if (tot.error > 0) counters.push({ key: "error", node: <span className="font-medium text-red-700 dark:text-red-400">{t("count.error", { n: tot.error })}</span> });
  if (tot.cancelled > 0) counters.push({ key: "cancelled", node: <span className="text-amber-700 dark:text-amber-400">{t("export.stoppedN", { n: tot.cancelled })}</span> });

  return (
    <DestLabelCtx.Provider value={r.labels ?? {}}>
    <div className="space-y-4" data-testid="run-view" data-status={r.status}>
      {!running && !cleaned && (!success || problems) && <ExportRecovery key={runId} runId={runId} onStarted={onStarted} />}
      {!running && (
        <div className="space-y-2" data-testid="run-actions">
          <div className="flex flex-wrap justify-end gap-2">
            {r.can_retry_failed && (
              <Button variant="primary" onClick={() => retry.mutate(runId)} disabled={retry.isPending}>
                {retry.isPending ? t("export.starting") : t("export.retryFailedFiles")}
              </Button>
            )}
            <Button onClick={onNew} disabled={retry.isPending}>{t("export.newExport")}</Button>
          </div>
          {retry.error && retry.variables === runId && <Alert tone="error">{errMsg(retry.error)}</Alert>}
        </div>
      )}

      <Section
        testId="export-step-2"
        title={
          <span className="flex items-center gap-2">
            {success && outcomeWarnings === 0 && <Check size={18} aria-hidden className="text-green-700 dark:text-green-400" />}
            {success && outcomeWarnings > 0 && <AlertTriangle size={18} aria-hidden className="text-amber-700 dark:text-amber-400" />}
            {outcomeWarnings > 0 ? t("export.completedWithWarnings", { n: outcomeWarnings }) : t("export.runTitle", { name: r.profile_name, status: STATUS_LABEL[r.status] ?? r.status })}
          </span>
        }
        subtitle={`${outcomeWarnings > 0 ? `${r.profile_name} · ` : ""}${r.destinations.map((d) => destLabel(d, r.labels)).join(" + ")}`}
        actions={
          running && (
            <Button variant="danger-ghost" icon={Square} onClick={() => setConfirmStop(true)} disabled={cancel.isPending}>
              {t("export.stopExport")}
            </Button>
          )
        }
      >
        <Progress done={tot.done} total={tot.total} tone={tone} />
        <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm" data-testid="run-counts">
          {counters.map((c) => (
            <span key={c.key}>{c.node}</span>
          ))}
        </div>
        {r.error && <Alert tone="error">{t.msg(r.error)}</Alert>}
        {running && r.rg_progress?.active && r.rg_progress.total > 0 && (
          <p className="text-sm text-indigo-700 dark:text-indigo-300" data-testid="rg-stage">
            <Badge tone="accent" className="mr-1">ReplayGain</Badge>
            {t("export.loudnessProgress", { done: r.rg_progress.done, total: r.rg_progress.total })}
          </p>
        )}
        {running && r.current.length > 0 && (
          <ul className="space-y-0.5 font-mono text-xs text-zinc-500 dark:text-zinc-400" data-testid="current-files">
            {r.current.slice(0, 6).map((c) => (
              <li key={`${c.destination}${c.path}`} className="truncate">
                <span className="mr-1 uppercase">{destLabel(c.destination, r.labels)}</span>
                {c.stage === "verify" && <Badge tone="info" className="mr-1">{t("export.verification")}</Badge>}
                {c.path}
              </li>
            ))}
          </ul>
        )}
        <div>
          <button className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400" aria-expanded={albumsShown} onClick={() => setAlbumsOpen(!albumsShown)} data-testid="run-albums-toggle">
            {albumsShown ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} {t("export.albumsN", { n: r.albums.length })}
          </button>
          {albumsShown && (
            <ul className="mt-1 divide-y divide-zinc-100 dark:divide-zinc-800" data-testid="run-albums">
              {r.albums.map((a) => (
                <AlbumRow key={a.album_id ?? a.name} a={a} />
              ))}
            </ul>
          )}
        </div>
        <RunOutcomes r={r} />
      </Section>

      {(r.errors?.length ?? 0) > 0 && (
        <div className="card space-y-2 p-4" data-testid="run-errors">
          <button className="flex items-center gap-1 text-left text-sm font-semibold text-red-700 dark:text-red-400" onClick={() => setShowErrors(!showErrors)} aria-expanded={showErrors}>
            {showErrors ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} {t("export.errorsAndFailed", { n: tot.error + tot.verify_failed })}
          </button>
          {showErrors && (
            <ul className="space-y-1 text-xs">
              {r.errors!.map((e) => (
                <li key={e.id} className="rounded-chip bg-red-50 p-2 dark:bg-red-950/30">
                  <div className="font-mono">
                    <span className="mr-1 uppercase">{destLabel(e.destination, r.labels)}</span>
                    {e.path || e.src_rel}
                    {e.status === "verify_failed" && <Badge tone="error" className="ml-2">{t("export.verificationFailed")}</Badge>}
                  </div>
                  <div className="text-red-700 dark:text-red-400">{t.msg(e.message)}</div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {(r.forced?.length ?? 0) > 0 && (
        <div className="card space-y-2 p-4" data-testid="run-forced">
          <h3 className="text-sm font-semibold text-amber-700 dark:text-amber-400">{t("export.forcedCorruptN", { n: r.forced!.length })}</h3>
          <ul className="space-y-1 text-xs">
            {r.forced!.map((e) => (
              <li key={e.id} className="rounded-chip bg-amber-50 p-2 dark:bg-amber-950/30">
                <div className="font-mono">
                  <span className="mr-1 uppercase">{destLabel(e.destination, r.labels)}</span>
                  {e.path || e.src_rel} <span className="font-sans text-zinc-500 dark:text-zinc-400">({e.status === "verified" ? t("export.verifiedWord") : e.status === "verify_failed" ? t("export.verificationFailed") : e.status})</span>
                </div>
                {e.message && <div className="text-amber-800 dark:text-amber-300">{t.msg(e.message)}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}

      <Section title={t("common.cleanup")} subtitle={t("export.removeTheExported")} testId="export-step-3" className={running ? "opacity-70" : ""}>
        {cleaned ? (
          <CleanupReportView report={cleaned} />
        ) : running ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.availableOnceThe")}</p>
        ) : exportedSomething ? (
          <div className="space-y-2">
            <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.useCleanUp")}</p>
            <Link to="/cleanup" className="btn btn-primary" data-testid="cleanup-open">
              {t("export.continueToCleanup")} <ArrowRight size={14} aria-hidden />
            </Link>
          </div>
        ) : (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.noExportedFiles")}</p>
        )}
      </Section>

      <ConfirmDialog
        open={confirmStop}
        title={t("export.stopTheExport")}
        message={stopExportMessage()}
        confirmLabel={t("export.stopExport2")}
        cancelLabel={t("export.continueTheExport")}
        danger
        busy={cancel.isPending}
        onConfirm={() => cancel.mutate()}
        onCancel={() => setConfirmStop(false)}
      />
    </div>
    </DestLabelCtx.Provider>
  );
}

function ExportFlow({ search }: { search: ExportAlbumSearch }) {
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const flow = useFlowStatus();
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: ws.data?.status === "loaded" });
  // Do not subscribe to the destination entry during the empty-workspace redirect.
  const entry = useLocation({ select: (loc) => ws.data?.status === "loaded" ? loc.state : undefined });
  const resumed = exportReturnForSetup(ws.data?.id, entry?.__TSR_key, entry?.exportResumeKey);
  const [runId, setRunId] = useState<number | null>(null);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const [reportShown, setReportShown] = useState(false);
  // Only restore a local selection while its check is running or still available on this server.
  const scope = JSON.stringify([ws.data?.id, search.only, search.exclude, search.selection]);
  const saved = !resumed && !entry?.sharedReview ? savedSelection(scope) : null;
  const previous = useQuery({
    queryKey: ["saved-export", saved?.id],
    enabled: !!saved,
    queryFn: () => request<Review[]>("api/reviews"),
    gcTime: 0,
    retry: false,
  });
  if (!ws.data || (search.selection === undefined && !flow.ready)) return <QueryState of={[ws, ...flow.queries]} />;
  // nothing to export without a workspace: the Workspace page offers the purchases and the folder browser
  if (ws.data?.status !== "loaded") return <Navigate to="/" replace />;
  const latest = runs.data?.[0];
  // tags changed after the last finished run: a new export is what is wanted, the old report stays one click away
  const staleReport = !!latest && latest.status !== "running" && flow.stale && !reportShown;
  const showLatest = (entry?.sharedReview?.kind !== "export" || reportShown || latest?.status === "running") && search.selection === undefined && (!resumed || reportShown || latest?.status === "running");
  const shown = runId ?? (latest && latest.id !== dismissed && !staleReport && showLatest ? latest.id : null);
  if (shown === null && saved && previous.isPending) return <QueryState of={[previous]} />;
  const savedAlbums = saved && previous.data?.some(r =>
    r.kind === "export" && r.workspace === ws.data?.id && r.key === saved.id) ? saved.albums : undefined;
  return shown !== null ? (
    <RunView
      runId={shown}
      onStarted={setRunId}
      onNew={() => {
        setDismissed(shown);
        setRunId(null);
      }}
    />
  ) : (
    <Setup savedAlbums={savedAlbums} key={`${ws.data.id}:${entry?.__TSR_key}`} workspaceId={ws.data.id} search={search} onStarted={setRunId} onShowReport={latest && search.selection === undefined ? () => (setDismissed(null), setReportShown(true)) : undefined} />
  );
}

export function ExportPage() {
  const t = useT();
  const search = useSearch({ strict: false }) as ExportAlbumSearch;
  return (
    <div className="space-y-4">
      <PageHeader title={t("common.export")} subtitle={t("export.writeTheWorkspace")} />
      <FlowSteps />
      <ExportFlow key={search.selection} search={search} />
    </div>
  );
}

// A provider's assisted profile is scoped to the current purchase. Manual
// exports retain their own preference across workspaces.
function useExportProfileChoice() {
  const workspace = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const persistent = usePersistentState<number | null>("flacflow.exportProfile", null);
  const assisted = workspace.data?.assisted;
  const [choice, setChoice] = useState<number | null>(null);
  return assisted ? [choice ?? assisted.profile_id, setChoice] as const : persistent;
}

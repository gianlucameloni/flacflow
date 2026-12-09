import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, useNavigate, useSearch } from "@tanstack/react-router";
import { AlertTriangle, Check, ChevronDown, ChevronRight, ExternalLink, FolderSync, Info, Play, Square, X } from "lucide-react";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, destLabel, type Destination } from "../api/types";
import type { AlbumSummary, AutoOptions, ExportRun, Tier, CleanupReport, DestAlbumCheck, DestCheckState, ExportPlan, PlanItem, RunAlbum } from "../api/types";
import { AlbumStatus } from "../components/AlbumStatus";
import { albumStatus } from "../components/statusModel";
import { CleanupDialog } from "../components/CleanupDialog";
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
import { Field } from "../components/ui/Field";
import { PageHeader } from "../components/ui/PageHeader";
import { Progress } from "../components/ui/Progress";
import { Segmented } from "../components/ui/Tabs";
import { Section } from "../components/ui/Section";
import { Spinner } from "../components/ui/Spinner";
import { HISTORY_EVENT, toastUndoable } from "../hooks/useHistory";
import { useFlowStatus } from "../hooks/useFlowStatus";
import { usePersistentState } from "../hooks/usePersistentState";
import { albumTitle } from "../lib";
import { type ErrorGroup, groupPlanErrors, splitTechnical } from "./planErrors";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { labelMap, useT, type MessageKey, type MsgText } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

const STATUS_LABEL = labelMap("runStatus");
const HOOK_STATUS = labelMap("hookStatus");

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
}: {
  groups: ErrorGroup[];
  albums: AlbumSummary[];
  onRunPipeline: (albumId: number) => void;
  onForce: (trackIds: number[]) => void;
  onExclude: (albumIds: number[]) => void;
  onShowRows: () => void;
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
          <div key={albumId} className="space-y-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm dark:border-red-800 dark:bg-red-950/30" data-testid="error-album">
            <div className="flex flex-wrap items-center gap-2">
              <strong>{gs[0]?.albumName}</strong>
              <span className="ml-auto flex flex-wrap items-center gap-2">
                {!onlyCorrupt && (
                  <Link to="/album/$albumId" params={{ albumId: String(albumId) }} className="btn btn-sm" data-testid="open-album">
                    <ExternalLink size={14} aria-hidden /> {t("export.openAlbum")}
                  </Link>
                )}
                {!onlyCorrupt && (
                  <Button size="sm" icon={Play} data-testid="run-pipeline-album" title={sug ? t("export.assignSuggestedTitle", { name: sug }) : undefined} onClick={() => onRunPipeline(albumId)}>
                    {sug ? t("export.assignAndRun", { name: sug }) : t("common.runPipeline2")}
                  </Button>
                )}
                <Button size="sm" data-testid="exclude-album" onClick={() => onExclude([albumId])}>
                  {t("export.excludeAlbum")}
                </Button>
              </span>
            </div>
            <ul className="space-y-2">
              {gs.map((g) => {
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
    return check ? [{ id: String(id), check }] : [];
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
  const t = useT();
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
    const aux = <K extends "cover" | "extra" | "manifest" | "playlist" | "checksum" | "lrc">(
      kind: K,
      list: { album_id: number; destination: Destination; path: string; errors: MsgText[]; exists: boolean; src_rel?: string; shared?: boolean }[],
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
    const covers = aux("cover", plan.covers, t("tools.cover"));
    const extras = aux("extra", plan.extras ?? [], t("tools.extra"));
    const manifests = aux("manifest", plan.manifests ?? [], t("tools.manifest"));
    const playlists = aux("playlist", plan.playlists ?? [], t("tools.playlist"));
    const checksums = aux("checksum", plan.checksums ?? [], t("tools.checksum"));
    const lrcs = aux("lrc", plan.lrcs ?? [], t("tools.lrc"));
    return [...items, ...covers, ...extras, ...manifests, ...playlists, ...checksums, ...lrcs].filter(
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
          label={t("export.rowFilter")}
          value={filter}
          onChange={setFilter}
          items={[
            { value: "all", label: t("export.filterAll", { n: plan.item_count + (plan.extras?.length ?? 0) + (plan.manifests?.length ?? 0) + (plan.playlists?.length ?? 0) + (plan.checksums?.length ?? 0) + (plan.lrcs?.length ?? 0) }) },
            { value: "errors", label: t("export.filterErrors", { n: plan.error_count }) },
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
        <input className="input w-56" placeholder={t("export.filter")} aria-label={t("export.filterTheRows")} value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card max-h-[28rem] overflow-auto" data-testid="plan-table">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 z-10 bg-zinc-100 dark:bg-zinc-800">
            <tr>
              <th className="px-2 py-1">{t("common.source")}</th>
              <th className="px-2 py-1">{t("export.destinationRelativePath")}</th>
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
                    <Badge>{label(d)}</Badge> <span className="text-zinc-500 dark:text-zinc-400">{t("export.baseFolder")}</span>{" "}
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
                      {r.path ? <span data-testid="plan-path">{r.path}</span> : <em className="text-red-700 dark:text-red-400">{t("export.noPath")}</em>}
                      {r.errors.map((e, i) => (
                        <PlanMessage key={i} msg={e} tone="error" />
                      ))}
                      {r.warnings.map((e, i) => (
                        <PlanMessage key={i} msg={e} tone="warn" />
                      ))}
                    </td>
                    <td className="whitespace-nowrap px-2 py-1">
                      {r.exists && <Badge>{t("export.exists")}</Badge>}
                      {r.shared && (
                        <Badge title={t("export.anotherDestinationAlready")}>{t("export.shared")}</Badge>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-2 py-1">
                      {r.kind === "track" && (r.integrity === "corrupt" || r.forced) && (
                        <label
                          className="inline-flex cursor-pointer items-center gap-1 rounded border border-red-300 bg-white px-1.5 py-0.5 font-sans text-red-700 dark:border-red-800 dark:bg-zinc-900 dark:text-red-400"
                          title={t("export.exportThisCorrupt")}
                        >
                          <input type="checkbox" data-testid="force-toggle" checked={r.forced} onChange={(e) => onForce(r.track_id, e.target.checked)} />
                          {t("export.force2")}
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
      </div>
    </div>
  );
}

/** One post-export outcome (MD5, ReplayGain, media server, hook) as a row of the run card: same layout for all of them. */
function OutcomeRow({ ok, label, children, detail, testId }: { ok: boolean; label: string; children: React.ReactNode; detail?: React.ReactNode; testId: string }) {
  const Icon = ok ? Check : AlertTriangle;
  return (
    <li className="grid grid-cols-[1rem_8rem_minmax(0,1fr)] items-start gap-x-2 py-1.5 text-sm" data-testid={testId} data-ok={ok ? "1" : "0"}>
      <Icon size={14} aria-hidden className={`mt-0.5 ${ok ? "text-green-700 dark:text-green-400" : "text-amber-700 dark:text-amber-400"}`} />
      <span className="truncate font-medium" title={label}>{label}</span>
      <div className={`min-w-0 ${ok ? "text-zinc-700 dark:text-zinc-300" : "text-amber-800 dark:text-amber-300"}`}>
        {children}
        {detail}
      </div>
    </li>
  );
}

/** What happened after the files were written: MD5, ReplayGain, media server scans and scripts (a failure is a warning, never an export error). */
function runOutcomeWarnings(r: ExportRun): number {
  return (
    (r.media_servers?.servers.filter((s) => !s.ok).length ?? 0) +
    (r.hooks?.hooks.filter((h) => h.status !== "ok").length ?? 0) +
    (r.replaygain && r.replaygain.warnings.length > 0 ? 1 : 0)
  );
}

function RunOutcomes({ r }: { r: ExportRun }) {
  const t = useT();
  const g = (v: number | null) => (v === null ? "—" : `${v.toFixed(2)} dB`);
  const rg = r.replaygain && r.replaygain.albums.length > 0 ? r.replaygain : null;
  const servers = r.media_servers?.servers ?? [];
  const hooks = r.hooks?.hooks ?? [];
  const md5 = r.md5_filled ?? 0;
  if (!rg && servers.length === 0 && hooks.length === 0 && md5 === 0) return null;
  return (
    <div data-testid="run-outcomes">
      <div className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("export.afterOutcomes")}</div>
      <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
        {md5 > 0 && (
          <OutcomeRow ok label="MD5" testId="run-md5-filled">
            {t("export.md5Filled", { n: md5 })}
          </OutcomeRow>
        )}
        {rg && (
          <OutcomeRow
            ok={rg.warnings.length === 0}
            label="ReplayGain"
            testId="run-replaygain"
            detail={
              <details className="text-xs">
                <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("status.details")}</summary>
                <ul className="space-y-0.5">
                  {rg.albums.map((a) => (
                    <li key={a.album_id}>
                      <span className="font-medium">{a.name}</span> — {t("export.rgTracks", { n: a.tracks, min: g(a.track_gain_min), max: g(a.track_gain_max) })}
                      {a.mode === "album" && `, ${t("export.rgAlbum", { gain: g(a.album_gain) })}${a.album_peak !== null ? ` (${t("export.rgPeak", { peak: a.album_peak.toFixed(6) })})` : ""}`}
                    </li>
                  ))}
                </ul>
                {rg.warnings.map((w, i) => (
                  <p key={i} data-testid="replaygain-warnings" className="text-amber-700 dark:text-amber-400">{t.msg(w)}</p>
                ))}
              </details>
            }
          >
            {t("export.rgAlbumsN", { n: rg.albums.length })}
            {rg.warnings.length > 0 && ` — ${t.msg(rg.warnings[0]!)}`}
          </OutcomeRow>
        )}
        {servers.map((s) => (
          <OutcomeRow key={`ms${s.id}`} ok={s.ok} label={s.name} testId="run-media-server">
            {s.ok ? t.msg(s.message) || t("export.scanRequested") : `${t("export.scanFailed")} — ${t.msg(s.message)}`}
          </OutcomeRow>
        ))}
        {hooks.map((h) => (
          <OutcomeRow
            key={`h${h.script}`}
            ok={h.status === "ok"}
            label={h.script}
            testId="run-hook"
            detail={
              h.output.trim() !== "" && (
                <details className="mt-1 text-xs">
                  <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("hooks.outputTail")}</summary>
                  <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded bg-zinc-100 p-2 font-mono text-[11px] text-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">{h.output}</pre>
                </details>
              )
            }
          >
            {HOOK_STATUS[h.status]}
            {h.exit_code !== null && ` · ${t("hooks.exitCode", { code: h.exit_code })}`} · {t("hooks.seconds", { s: h.duration })}
            {h.message && h.status !== "ok" && ` — ${t.msg(h.message)}`}
          </OutcomeRow>
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ section 1: profile and albums

function AlbumChoiceRow({ a, checked, onToggle }: { a: AlbumSummary; checked: boolean; onToggle: () => void }) {
  const t = useT();
  return (
    <li>
      <label className="grid cursor-pointer grid-cols-[auto_minmax(0,1fr)_auto_auto] items-center gap-x-3 px-3 py-1.5 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/50" data-testid="export-album-row">
        <input type="checkbox" checked={checked} onChange={onToggle} />
        <span className="min-w-0 truncate">
          <span className="font-medium">{albumTitle(a)}</span> <span className="text-zinc-500 dark:text-zinc-400">— {a.artist ?? "?"}</span>
        </span>
        <span className="whitespace-nowrap text-right text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{t("count.track", { n: a.track_count })}</span>
        <span data-testid="export-album-badges">
          <AlbumStatus album={a} density="row" />
        </span>
      </label>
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
  if (pending > 0) bits.push({ text: t("export.pipelinePendingN", { n: pending }), tone: "warn" });
  return (
    <p className="flex flex-wrap items-center gap-x-2 text-sm" data-testid="selection-summary">
      {bits.length === 0 ? (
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

function Setup({ onStarted, onShowReport }: { onStarted: (id: number) => void; /** set when the report of the last run can be shown instead */ onShowReport?: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const search = useSearch({ strict: false }) as { exclude?: string };
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const [profileId, setProfileId] = usePersistentState<number | null>("flacflow.exportProfile", null);
  const [dests, setDests] = useState<Record<Destination, boolean> | null>(null);
  const [selected, setSelected] = useState<Set<number> | null>(null);
  const [plan, setPlan] = useState<ExportPlan | null>(null);
  /** the request key the plan on screen was computed for: a plan of another key must not be started */
  const [planKey, setPlanKey] = useState("");
  // how to treat files already at the destination: «skip» is preselected (the safe answer)
  const [conflict, setConflict] = useState<"skip" | "overwrite">("skip");
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  // corrupt tracks the user chose to export anyway (sent as force_tracks)
  const [forced, setForced] = useState<Set<number>>(new Set());
  const [forceAsk, setForceAsk] = useState<number[] | null>(null);
  const [pipeAlbum, setPipeAlbum] = useState<number | null>(null);
  const [rowsOpen, setRowsOpen] = useState(false);
  // bumped when something outside the form changes what the plan would be (undo / redo, pipeline, a fix)
  const [tick, setTick] = useState(0);

  const profile = profiles.data?.find((p) => p.id === profileId) ?? profiles.data?.[0];
  useEffect(() => {
    if (profile) setDests({ flac: profile.flac.enabled, mp3: profile.mp3.enabled, opus: profile.opus?.enabled ?? false, flac_lite: profile.flac_lite?.enabled ?? false });
    setPlan(null);
  }, [profile?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  // an undo / redo changes the tags the plan was computed from: compute it again
  useEffect(() => {
    const again = () => setTick((n) => n + 1);
    window.addEventListener(HISTORY_EVENT, again);
    return () => window.removeEventListener(HISTORY_EVENT, again);
  }, []);
  const allIds = useMemo(() => (albums.data ?? []).map((a) => a.id), [albums.data]);
  const excluded = useMemo(() => new Set((search.exclude ?? "").split(",").map(Number)), [search.exclude]);
  const sel = selected ?? new Set(allIds.filter((id) => !excluded.has(id)));
  const activeDests = DESTINATIONS.filter((d) => dests?.[d]);
  // destination check (DESIGN 14.3): ask for it again whenever the profile, its template or the
  // destinations change (the server starts a job only when something really changed)
  const checkKey = profile ? JSON.stringify([profile.id, profile.flac, profile.mp3, profile.opus, profile.flac_lite, activeDests]) : "";
  useEffect(() => {
    if (!profile || activeDests.length === 0) return;
    api
      .destCheckEnsure(profile.id, activeDests)
      .then(() => qc.invalidateQueries({ queryKey: ["dest-check"] }))
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [checkKey]);

  // the preview computes itself (UX review 2, C): on open and whenever the albums, destinations, profile or forced
  // tracks change, debounced; only the latest answer is kept
  const wantKey = profile && dests ? JSON.stringify([checkKey, [...sel].sort((x, y) => x - y), [...forced].sort((x, y) => x - y), tick]) : "";
  const seq = useRef(0);
  const preview = useMutation({
    mutationFn: async (key: string) => {
      const n = ++seq.current;
      const p = await api.exportPlan({
        profile_id: profile!.id,
        destinations: activeDests,
        album_ids: sel.size === allIds.length ? null : [...sel],
        force_tracks: [...forced],
      });
      return { p, key, n };
    },
    onSuccess: ({ p, key, n }) => {
      if (n !== seq.current) return;
      setPlan(p);
      setPlanKey(key);
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const canPreview = !!profile && activeDests.length > 0 && sel.size > 0 && albums.isSuccess;
  useEffect(() => {
    if (!canPreview || wantKey === "") return;
    const id = window.setTimeout(() => preview.mutate(wantKey), 350);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wantKey, canPreview]);
  const recompute = () => preview.mutate(wantKey);
  const fresh = plan !== null && planKey === wantKey;
  const fix = useMutation({
    mutationFn: (albumId: number) => api.fixAlbumArtist(albumId),
    onSuccess: () => {
      toastUndoable(qc, t("export.albumartistSetOn"), t("export.albumartistRestored"));
      void qc.invalidateQueries();
      setTick((n) => n + 1);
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
        conflict: plan!.existing_count > 0 ? conflict : null,
        force_tracks: [...forced],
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

  if (profiles.isLoading || albums.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  if (!profile)
    return (
      <EmptyState title={t("export.noExportProfile")} action={<Link to="/settings" className="btn">{t("export.createAProfile")}</Link>}>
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
  const list = albums.data ?? [];
  /** «Esegui pipeline…» from the plan: the dialog runs it with the effective provider and assigns it on Apply */
  const runPipelineFor = (albumId: number) => setPipeAlbum(albumId);
  const selectedAlbums = list.filter((a) => sel.has(a.id));
  const excludeAlbums = (ids: number[]) => setSelected(new Set([...sel].filter((id) => !ids.includes(id))));
  const canStart = !!plan && fresh && plan.ok && !start.isPending && !preview.isPending;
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
      <Section title={t("export.profileAndAlbums")} subtitle={t("export.chooseTheExport")} testId="export-step-1">
        <div className="flex flex-wrap items-end gap-4">
          <Field label={t("common.exportProfile")}>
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
                onChange={(e) => setDests({ ...(dests as Record<Destination, boolean>), [d]: e.target.checked })}
              />
              {destLabel(d, undefined, profile.opus)}
            </label>
          ))}
          <Link to="/settings" search={{ tab: "export" }} className="link pb-1.5 text-sm">
            {t("export.editProfiles")}
          </Link>
        </div>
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
          <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800" data-testid="album-select">
            {list.map((a) => (
              <AlbumChoiceRow key={a.id} a={a} checked={sel.has(a.id)} onToggle={() => toggleAlbum(a.id)} />
            ))}
          </ul>
        </div>
      </Section>

      <Section
        title={t("export.previewAndStart")}
        subtitle={t("export.computeWhatWould")}
        testId="export-step-2"
        actions={
          <button className="link text-sm" disabled={!canPreview || preview.isPending} onClick={recompute} data-testid="recompute">
            {t("export.recomputePreview")}
          </button>
        }
      >
        {/* the summary and the start button, side by side: nothing else to press */}
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-zinc-200 p-3 dark:border-zinc-700" data-testid="export-summary">
          <div className="min-w-0 flex-1 space-y-0.5 text-sm">
            {!canPreview ? (
              <span className="text-zinc-500 dark:text-zinc-400">{t("export.noPreviewChoose")}</span>
            ) : !plan ? (
              <span className="flex items-center gap-2 text-zinc-500 dark:text-zinc-400" data-testid="plan-computing">
                <Spinner /> {t("export.computingThePreview")}
              </span>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1" data-testid="plan-header">
                  <span>
                    <strong>{plan.item_count}</strong> {t("export.filesToWrite")}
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
                  {(preview.isPending || !fresh) && (
                    <span className="flex items-center gap-1 text-xs text-zinc-500 dark:text-zinc-400">
                      <Spinner /> {t("export.computing")}
                    </span>
                  )}
                </div>
                <div className="text-zinc-500 dark:text-zinc-400">
                  {!plan.ok ? t("export.fixTheBlocking") : t("export.readyToWriteN", { n: plan.item_count })}
                </div>
              </>
            )}
          </div>
          {blockedIds.length > 0 && blockedIds.length < sel.size && (
            <Button data-testid="export-without-blocked" onClick={() => excludeAlbums(blockedIds)}>
              {t("export.exportWithoutBlocked")}
            </Button>
          )}
          <Button
            variant="primary"
            icon={Play}
            disabled={!canStart}
            data-testid="start-export"
            onClick={() => (hasPresent && conflict === "overwrite" ? setConfirmOverwrite(true) : start.mutate())}
          >
            {start.isPending ? t("export.starting") : t("export.startExport")}
          </Button>
        </div>

        {plan && (
          <div className={`space-y-3 ${fresh ? "" : "opacity-60"}`} data-testid="plan">
            <ul className="space-y-0.5 text-sm" data-testid="plan-bases">
              {plan.destinations.map((d) => (
                <li key={d}>
                  <Badge className="mr-2">{destLabel(d, plan.labels)}</Badge>
                  <span className="text-zinc-500 dark:text-zinc-400">{t("export.baseFolder")}</span> <code className="break-all">{plan.bases[d] ?? "—"}</code>
                </li>
              ))}
            </ul>

            <ExtrasSummary plan={plan} />

            {/* tier 1: blocks the export (red) */}
            {plan.errors.map((e, i) => (
              <Alert key={i} tone="error">
                {t.msg(e)}
              </Alert>
            ))}
            {groups.length > 0 && (
              <ErrorGroups groups={groups} albums={list} onRunPipeline={runPipelineFor} onForce={(ids) => setForceAsk(ids)} onExclude={excludeAlbums} onShowRows={() => setRowsOpen(true)} />
            )}

            {/* tier 2: needs a decision (amber, always open, one-click fix) */}
            {(plan.splits.length > 0 || hasPresent || decisionWarns.length > 0) && (
              <div className="space-y-3 rounded-md border border-amber-400 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-950/30" data-testid="plan-decision-block">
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
                    <DestCheckWarnings plan={plan} kind="present" />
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
                      <li key={i} className="flex items-center gap-1">
                        <AlertTriangle size={14} aria-hidden className="shrink-0" /> {t.msg(w)}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {/* tier 3: notes (neutral, collapsed, never counted) */}
            {nNotes > 0 && (
              <details className="rounded-md border border-zinc-200 p-3 text-sm dark:border-zinc-700" data-testid="plan-notes">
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

            <details open={rowsOpen} onToggle={(e) => setRowsOpen((e.currentTarget as HTMLDetailsElement).open)} data-testid="plan-rows">
              <summary className="cursor-pointer text-sm font-medium">{t("export.fileDetailsN", { n: plan.item_count })}</summary>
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

      <Section title={t("common.cleanup")} subtitle={t("export.afterTheExportYouCan")} className="opacity-70" testId="export-step-3">
        <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.availableOnceThe")}</p>
      </Section>

      <PipelineDialog
        request={pipeAlbum !== null ? { album_ids: [pipeAlbum] } : null}
        title={t("workspace.runPipelineTitle", { name: list.find((a) => a.id === pipeAlbum)?.name ?? t("export.albumWord") })}
        onClose={() => setPipeAlbum(null)}
        onApplied={() => {
          toast(t("export.pipelineAppliedRecomputing"));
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
        open={confirmOverwrite}
        title={t("export.overwriteTheExisting")}
        message={t("export.overwriteMessage", { n: plan?.existing_count ?? 0 })}
        confirmLabel={t("export.overwriteAndExport")}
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
      <Progress size="sm" done={a.done} total={a.total} tone={a.error || a.verify_failed ? "error" : ok && a.done >= a.total ? "ok" : "info"} />
    </li>
  );
}

/**
 * After a clean run for a recognised provider, the cleanup step offers the automatic mode of that provider (only when
 * it is not enabled already): the next purchase of it could go from the source to the destinations with no one here.
 */
function AutoModeSuggestion({ run }: { run: ExportRun }) {
  const t = useT();
  const qc = useQueryClient();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const enable = useMutation({
    mutationFn: (p: { id: number; auto: AutoOptions }) => api.patchProvider(p.id, { auto: p.auto }),
    onSuccess: (_d, p) => {
      void qc.invalidateQueries({ queryKey: ["providers"] });
      toast(t("export.autoEnabled", { name: providers.data?.providers.find((x) => x.id === p.id)?.name ?? "" }));
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const ids = new Set(run.albums.map((a) => a.album_id));
  const used = (albums.data ?? []).filter((a) => ids.has(a.id));
  const profile = profiles.data?.find((p) => p.name === run.profile_name);
  if (used.length === 0 || used.some((a) => a.provider_id === null) || !profile) return null;
  const todo = [...new Set(used.map((a) => a.provider_id as number))]
    .map((id) => providers.data?.providers.find((p) => p.id === id))
    .filter((p): p is NonNullable<typeof p> => !!p && !p.auto.enabled);
  if (todo.length === 0) return null;
  return (
    <div className="space-y-1" data-testid="auto-suggestion">
      {todo.map((p) => (
        <div key={p.id} className="flex flex-wrap items-center gap-2 rounded-md border border-sky-300 bg-sky-50 p-2 text-sm dark:border-sky-800 dark:bg-sky-950/30">
          <Info size={14} aria-hidden className="shrink-0" />
          <span className="min-w-0 flex-1">{t("export.couldBeAutomatic", { name: p.name })}</span>
          <Button size="sm" disabled={enable.isPending} data-testid="enable-auto" onClick={() => enable.mutate({ id: p.id, auto: { ...p.auto, enabled: true, export_profile_id: profile.id } })}>
            {t("export.enableAuto")}
          </Button>
        </div>
      ))}
    </div>
  );
}

function RunView({ runId, onNew, scrollToCleanup }: { runId: number; onNew: () => void; scrollToCleanup: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const navigate = useNavigate();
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
  // ?step=cleanup: bring the cleanup section into view once the report is on screen
  const hasReport = !!r;
  useEffect(() => {
    if (scrollToCleanup && hasReport) document.querySelector('[data-testid="export-step-3"]')?.scrollIntoView({ block: "center" });
  }, [scrollToCleanup, hasReport]);
  if (!r)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  const tot = r.totals;
  const running = r.status === "running";
  const cleaned = r.cleanup ?? report;
  const problems = tot.error > 0 || tot.verify_failed > 0;
  const success = r.status === "done" && !problems;
  const outcomeWarnings = r.status === "done" && !problems ? runOutcomeWarnings(r) : 0;
  const exportedSomething = tot.written + tot.verified + tot.skipped > 0;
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
  if (tot.error > 0) counters.push({ key: "error", node: <span className="font-medium text-red-700 dark:text-red-400">{t("count.error", { n: tot.error })}</span> });
  if (tot.cancelled > 0) counters.push({ key: "cancelled", node: <span className="text-amber-700 dark:text-amber-400">{t("export.stoppedN", { n: tot.cancelled })}</span> });

  return (
    <DestLabelCtx.Provider value={r.labels ?? {}}>
    <div className="space-y-4" data-testid="run-view" data-status={r.status}>
      {!running && (
        <div className="flex justify-end" data-testid="run-actions">
          <Button onClick={onNew}>{t("export.newExport")}</Button>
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
                <AlbumRow key={a.album_id ?? a.name} a={a} ok={success} />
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
                <li key={e.id} className="rounded bg-red-50 p-2 dark:bg-red-950/30">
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
              <li key={e.id} className="rounded bg-amber-50 p-2 dark:bg-amber-950/30">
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
            <Button variant="primary" icon={FolderSync} onClick={() => setCleanupOpen(true)} data-testid="cleanup-open">
              {t("export.cleanUpWorkspace2")}
            </Button>
            {success && (r.forced?.length ?? 0) === 0 && <AutoModeSuggestion run={r} />}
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
      <CleanupDialog
        runId={runId}
        open={cleanupOpen}
        onClose={() => setCleanupOpen(false)}
        onDone={(rep) => {
          setCleanupOpen(false);
          setReport(rep);
          toast(rep.workspace_closed ? t("export.cleanupDoneOpenNext") : t("export.cleanupDone"));
          if (rep.workspace_closed) {
            // the archived / deleted source is no longer a purchase: look again so the list is right
            void api.checkPurchases().then((v) => qc.setQueryData(["purchases"], v)).catch(() => undefined);
          } else {
            void qc.invalidateQueries({ queryKey: ["export-run", runId] });
          }
          // back to the Workspace: its empty state lists the next purchases; after a partial cleanup it shows the albums left
          void navigate({ to: "/" });
        }}
      />
    </div>
    </DestLabelCtx.Provider>
  );
}

function ExportFlow() {
  const t = useT();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const flow = useFlowStatus();
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: ws.data?.status === "loaded" });
  const search = useSearch({ strict: false }) as { step?: string };
  const [runId, setRunId] = useState<number | null>(null);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const [reportShown, setReportShown] = useState(false);
  if (ws.isLoading || !flow.ready)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  // nothing to export without a workspace: the Workspace page offers the purchases and the folder browser
  if (ws.data?.status !== "loaded") return <Navigate to="/" replace />;
  const latest = runs.data?.[0];
  const cleanupStep = search.step === "cleanup";
  // tags changed after the last finished run: a new export is what is wanted, the old report stays one click away
  const staleReport = !!latest && latest.status !== "running" && flow.stale && !cleanupStep && !reportShown;
  const shown = runId ?? (latest && latest.id !== dismissed && !staleReport ? latest.id : null);
  return shown !== null ? (
    <RunView
      runId={shown}
      scrollToCleanup={cleanupStep && shown === latest?.id}
      onNew={() => {
        setDismissed(shown);
        setRunId(null);
      }}
    />
  ) : (
    <Setup onStarted={setRunId} onShowReport={latest ? () => (setDismissed(null), setReportShown(true)) : undefined} />
  );
}

export function ExportPage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader title={t("common.export")} subtitle={t("export.writeTheWorkspace")} />
      <FlowSteps />
      <ExportFlow />
    </div>
  );
}

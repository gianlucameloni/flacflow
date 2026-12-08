import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, Check, ChevronDown, ChevronRight, ExternalLink, FolderSync, Info, Play, Square, X } from "lucide-react";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, destLabel, type Destination } from "../api/types";
import type { AlbumSummary, CleanupReport, DestAlbumCheck, DestCheckState, ExportPlan, HookReport, MediaScanReport, PlanItem, ReplayGainReport, RunAlbum } from "../api/types";
import { AnalysisBadge } from "../components/AnalysisBadge";
import { CleanupDialog } from "../components/CleanupDialog";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { AlbumBadges } from "../components/AlbumBadges";
import { CleanupReportView } from "../components/CleanupReportView";
import { HistoryPanel } from "../components/HistoryPanel";
import { IntegrityBadge } from "../components/IntegrityBadge";
import { stopExportMessage, fmtEta } from "../components/JobsBar";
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
import { albumTitle } from "../lib";
import { type ErrorGroup, groupPlanErrors, splitTechnical } from "./planErrors";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { labelMap, useT, type MessageKey, type MsgText } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

const STATUS_LABEL = labelMap("runStatus");
const HOOK_STATUS = labelMap("hookStatus");

const sameMsg = (a: MsgText, b: MsgText) => JSON.stringify(a) === JSON.stringify(b);
/** Plan warnings that the destination check did not already show. */
const planOnlyWarnings = (plan: ExportPlan) => plan.warnings.filter((w) => !plan.destination_check?.warnings.some((x) => sameMsg(x, w)));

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
  onShowRows,
}: {
  groups: ErrorGroup[];
  albums: AlbumSummary[];
  onRunPipeline: (albumId: number) => void;
  onForce: (trackIds: number[]) => void;
  onShowRows: () => void;
}) {
  const t = useT();
  const byAlbum = new Map<number, ErrorGroup[]>();
  for (const g of groups) byAlbum.set(g.albumId, [...(byAlbum.get(g.albumId) ?? []), g]);
  return (
    <div className="space-y-2" data-testid="plan-error-groups">
      {[...byAlbum.entries()].map(([albumId, gs]) => (
        <div key={albumId} className="space-y-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm dark:border-red-800 dark:bg-red-950/30" data-testid="error-album">
          <div className="flex flex-wrap items-center gap-2">
            <strong>{gs[0]?.albumName}</strong>
            <Badge tone="error">{t("count.problem", { n: gs.length })}</Badge>
            <span className="ml-auto flex flex-wrap items-center gap-2">
              <Link to="/album/$albumId" params={{ albumId: String(albumId) }} className="btn btn-sm" data-testid="open-album">
                <ExternalLink size={14} aria-hidden /> {t("export.openAlbum")}
              </Link>
              {(() => {
                const a = albums.find((x) => x.id === albumId);
                const sug = a && a.provider_id === null ? a.suggested_provider_name : null;
                return (
                  <Button
                    size="sm"
                    icon={Play}
                    data-testid="run-pipeline-album"
                    title={sug ? t("export.assignSuggestedTitle", { name: sug }) : undefined}
                    onClick={() => onRunPipeline(albumId)}
                  >
                    {sug ? t("export.assignAndRun", { name: sug }) : t("common.runPipeline2")}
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
                      {t("export.force")}
                    </Button>
                  )}
                </div>
                {g.cause && <p className="ml-5 text-xs text-zinc-600 dark:text-zinc-400">{t("export.probableCause", { cause: g.cause })}</p>}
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
  if (extras.length === 0 && manifests.length === 0 && playlists.length === 0 && checksums.length === 0) return null;
  const ids = [...new Set([...extras, ...manifests, ...playlists, ...checksums].map((x) => x.album_id))];
  const parts = [
    extras.length > 0 && t("export.extraFilesN", { n: extras.length }),
    manifests.length > 0 && `${t("export.manifestsN", { n: manifests.length })} (flacflow.json)`,
    playlists.length > 0 && t("export.playlistsN", { n: playlists.length }),
    checksums.length > 0 && t("export.checksumsN", { n: checksums.length }),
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
          return (
            <li key={id} data-testid="plan-extras-album">
              <details>
                <summary className="cursor-pointer">
                  <span className="font-medium">{plan.albums[String(id)] ?? t("common.album")}</span>{" "}
                  <span className="text-zinc-500 dark:text-zinc-400">
                    {[ex.length > 0 && t("export.extraFilesN", { n: ex.length }), mf.length > 0 && "manifest", pl.length > 0 && t("export.playlistsN", { n: pl.length }), ck.length > 0 && t("export.checksumsN", { n: ck.length })]
                      .filter(Boolean)
                      .join(" + ")}
                  </span>
                </summary>
                <ul className="ml-5 list-disc font-mono text-xs">
                  {[...ex, ...mf, ...pl, ...ck].map((x, i) => (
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

function DestCheckWarnings({ plan }: { plan: ExportPlan }) {
  const t = useT();
  const live = useQuery({ queryKey: ["dest-check"], queryFn: api.destCheck, refetchInterval: (q) => (q.state.data?.running ? 2000 : false) });
  const entries = destCheckEntries(plan, live.data).filter((e) => e.check.present.length > 0 || e.check.duplicates.length > 0);
  const running = live.data?.running || plan.destination_check.state === "running";
  if (entries.length === 0 && !running) return null;
  return (
    <ul className="space-y-1 text-sm text-amber-700 dark:text-amber-400" data-testid="plan-dest-check">
      {running && <li className="text-xs text-zinc-500 dark:text-zinc-400">{t("export.destinationCheckIn")}</li>}
      {entries.map(({ id, check }) => (
        <li key={id} data-testid="plan-dest-album">
          <details>
            <summary className="cursor-pointer">
              <AlertTriangle size={14} aria-hidden className="mr-1 inline" />
              «{check.name}»:{" "}
              {[...check.present.map((p) => t("export.alreadyPresentIn", { label: t.msg(p.label) })), ...(check.duplicates.length ? [t("export.likelyDuplicate")] : [])].join(", ")}
            </summary>
            <div className="ml-5 mt-1 space-y-1 text-xs text-zinc-700 dark:text-zinc-300">
              {check.present.map((p) => (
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
              {check.duplicates.map((d) => (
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
    const aux = <K extends "cover" | "extra" | "manifest" | "playlist" | "checksum">(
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
    return [...items, ...covers, ...extras, ...manifests, ...playlists, ...checksums].filter(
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
            { value: "all", label: t("export.filterAll", { n: plan.item_count + (plan.extras?.length ?? 0) + (plan.manifests?.length ?? 0) + (plan.playlists?.length ?? 0) + (plan.checksums?.length ?? 0) }) },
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

/** Scripts run after the export (DESIGN 17.10): a failure is a warning here, never an export error. */
function HookCard({ rep }: { rep: HookReport }) {
  const t = useT();
  const failed = rep.hooks.filter((h) => h.status !== "ok");
  return (
    <div className="card space-y-2 p-4" data-testid="run-hooks">
      <h3 className={`text-sm font-semibold ${failed.length ? "text-amber-700 dark:text-amber-400" : ""}`}>{t("hooks.title")}</h3>
      <ul className="space-y-2 text-xs">
        {rep.hooks.map((h) => (
          <li key={h.script} data-testid="run-hook">
            <div className={h.status === "ok" ? "" : "text-amber-700 dark:text-amber-400"}>
              <span className="font-mono font-medium">{h.script}</span>{" "}
              <Badge tone={h.status === "ok" ? "ok" : "warn"}>{HOOK_STATUS[h.status]}</Badge>
              {h.exit_code !== null && <span className="ml-2 text-zinc-500 dark:text-zinc-400">{t("hooks.exitCode", { code: h.exit_code })}</span>}
              <span className="ml-2 text-zinc-500 dark:text-zinc-400">{t("hooks.seconds", { s: h.duration })}</span>
              {h.message && h.status !== "ok" && <span className="ml-2">{t.msg(h.message)}</span>}
            </div>
            {h.output.trim() !== "" && (
              <details className="mt-1">
                <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("hooks.outputTail")}</summary>
                <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded bg-zinc-100 p-2 font-mono text-[11px] dark:bg-zinc-900">{h.output}</pre>
              </details>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Scans asked to the media servers once the export finished (DESIGN 14.9): a failure is a warning here. */
function MediaScanCard({ rep }: { rep: MediaScanReport }) {
  const t = useT();
  const failed = rep.servers.filter((s) => !s.ok);
  return (
    <div className="card space-y-2 p-4" data-testid="run-media-servers">
      <h3 className={`text-sm font-semibold ${failed.length ? "text-amber-700 dark:text-amber-400" : ""}`}>{t("common.mediaServer")}</h3>
      <ul className="space-y-0.5 text-xs">
        {rep.servers.map((s) => (
          <li key={s.id} className={s.ok ? "" : "text-amber-700 dark:text-amber-400"}>
            <span className="font-medium">{s.name}</span>{" "}
            {s.ok ? <Badge tone="ok">{t("export.scanRequested")}</Badge> : <Badge tone="warn">{t("export.scanFailed")}</Badge>} {t.msg(s.message)}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ReplayGainCard({ rep }: { rep: ReplayGainReport }) {
  const t = useT();
  const g = (v: number | null) => (v === null ? "—" : `${v.toFixed(2)} dB`);
  return (
    <div className="card space-y-2 p-4" data-testid="run-replaygain">
      <h3 className="text-sm font-semibold">ReplayGain</h3>
      <ul className="space-y-0.5 text-xs">
        {rep.albums.map((a) => (
          <li key={a.album_id}>
            <span className="font-medium">{a.name}</span>{" "}
            <span className="text-zinc-600 dark:text-zinc-400">
              — {t("export.rgTracks", { n: a.tracks, min: g(a.track_gain_min), max: g(a.track_gain_max) })}
              {a.mode === "album" && `, ${t("export.rgAlbum", { gain: g(a.album_gain) })}${a.album_peak !== null ? ` (${t("export.rgPeak", { peak: a.album_peak.toFixed(6) })})` : ""}`}
            </span>
          </li>
        ))}
      </ul>
      {rep.warnings.length > 0 && (
        <ul className="space-y-0.5 text-xs text-amber-700 dark:text-amber-400" data-testid="replaygain-warnings">
          {rep.warnings.map((w, i) => (
            <li key={i}>{t.msg(w)}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ section 1: profile and albums

function AlbumChoiceRow({ a, checked, onToggle }: { a: AlbumSummary; checked: boolean; onToggle: () => void }) {
  const t = useT();
  const warns = albumWarningItems(a);
  return (
    <li>
      <label className="grid cursor-pointer grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 px-3 py-1.5 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/50" data-testid="export-album-row">
        <input type="checkbox" checked={checked} onChange={onToggle} />
        <span className="min-w-0 truncate">
          <span className="font-medium">{albumTitle(a)}</span> <span className="text-zinc-500 dark:text-zinc-400">— {a.artist ?? "?"}</span>
        </span>
        <span className="whitespace-nowrap text-right text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{t("count.track", { n: a.track_count })}</span>
        <span className="col-start-2 col-end-4 flex flex-wrap items-center gap-1" data-testid="export-album-badges">
          <IntegrityBadge integrity={a.integrity} />
          <AnalysisBadge analysis={a.analysis} />
          {a.provider_name ? (
            <Badge title={t("export.assignedProvider")}>{a.provider_name}</Badge>
          ) : (
            <Badge tone="warn" title={t("export.noProviderAssigned")} data-testid="no-provider">
              <AlertTriangle size={12} aria-hidden /> {t("common.noProvider")}
            </Badge>
          )}
          <AlbumBadges album={a} />
          {warns.length > 0 && (
            <Badge tone={warns.some((w) => w.tone === "error") ? "error" : "warn"} title={warns.map((w) => w.text).join("\n")}>
              <AlertTriangle size={12} aria-hidden />
              {t("count.warning", { n: warns.length })}
            </Badge>
          )}
        </span>
      </label>
    </li>
  );
}

/** «2 album senza provider · 1 traccia corrotta · 3 con avvisi» for the selected albums. */
function SelectionSummary({ albums }: { albums: AlbumSummary[] }) {
  const t = useT();
  const noProvider = albums.filter((a) => a.provider_id === null).length;
  const corrupt = albums.reduce((n, a) => n + a.integrity.corrupt, 0);
  const warned = albums.filter((a) => albumWarningItems(a).length > 0).length;
  const bits: { text: string; tone: "warn" | "error" }[] = [];
  if (noProvider > 0) bits.push({ text: t("export.albumsWithoutProviderN", { n: noProvider }), tone: "warn" });
  if (corrupt > 0) bits.push({ text: t("common.corruptTracksN", { n: corrupt }), tone: "error" });
  if (warned > 0) bits.push({ text: t("export.withWarningsN", { n: warned }), tone: "warn" });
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

function Setup({ onStarted }: { onStarted: (id: number) => void }) {
  const t = useT();
  const qc = useQueryClient();
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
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

  const profile = profiles.data?.find((p) => p.id === profileId) ?? profiles.data?.[0];
  useEffect(() => {
    if (profile) setDests({ flac: profile.flac.enabled, mp3: profile.mp3.enabled, opus: profile.opus?.enabled ?? false, flac_lite: profile.flac_lite?.enabled ?? false });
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
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const fix = useMutation({
    mutationFn: (albumId: number) => api.fixAlbumArtist(albumId),
    onSuccess: () => {
      toastUndoable(qc, t("export.albumartistSetOn"), t("export.albumartistRestored"));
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
      <Section step={1} title={t("export.profileAndAlbums")} subtitle={t("export.chooseTheExport")} testId="export-step-1">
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
                onChange={(e) => {
                  setDests({ ...(dests as Record<Destination, boolean>), [d]: e.target.checked });
                  invalidate();
                }}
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
            <button className="link" onClick={() => (setSelected(new Set(allIds)), invalidate())}>
              {t("common.all")}
            </button>
            <button className="link" onClick={() => (setSelected(new Set()), invalidate())}>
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
        step={2}
        title={t("common.preview")}
        subtitle={t("export.computeWhatWould")}
        testId="export-step-2"
        actions={
          <Button variant={plan ? "secondary" : "primary"} disabled={!canPreview} onClick={() => preview.mutate(undefined)}>
            {preview.isPending ? t("export.computing") : plan ? t("export.recomputePreview") : t("export.computePreview")}
          </Button>
        }
      >
        {stale && !plan && (
          <Alert tone="info">{t("export.youUndidOr")}</Alert>
        )}
        {!plan && !stale && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.noPreviewChoose")}</p>}
        {plan && (
          <div className="space-y-3" data-testid="plan">
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <span>
                <strong>{plan.item_count}</strong> {t("export.filesToWrite")}
              </span>
              {plan.error_count > 0 ? (
                <span className="font-medium text-red-700 dark:text-red-400" data-testid="plan-errors">
                  {t("export.blockingErrorsN", { n: plan.error_count })}
                </span>
              ) : (
                <span className="text-green-700 dark:text-green-400">
                  <Check size={14} aria-hidden className="mr-1 inline" />
                  {t("export.noErrors")}
                </span>
              )}
              {plan.existing_count > 0 && <Badge>{t("export.alreadyExistingN", { n: plan.existing_count })}</Badge>}
            </div>
            <ul className="space-y-0.5 text-sm" data-testid="plan-bases">
              {plan.destinations.map((d) => (
                <li key={d}>
                  <Badge className="mr-2">{destLabel(d, plan.labels)}</Badge>
                  <span className="text-zinc-500 dark:text-zinc-400">{t("export.baseFolder")}</span> <code className="break-all">{plan.bases[d] ?? "—"}</code>
                </li>
              ))}
            </ul>

            <ExtrasSummary plan={plan} />

            {/* 1. blocking errors */}
            {plan.errors.map((e, i) => (
              <Alert key={i} tone="error">
                {t.msg(e)}
              </Alert>
            ))}
            {groups.length > 0 && (
              <ErrorGroups groups={groups} albums={list} onRunPipeline={runPipelineFor} onForce={(ids) => setForceAsk(ids)} onShowRows={() => setRowsOpen(true)} />
            )}

            {/* 2. conflicts: existing files */}
            {plan.existing_count > 0 && (
              <fieldset className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-800 dark:bg-amber-950/30" data-testid="plan-conflicts">
                <legend className="px-1 font-medium">{t("export.existingAtDestination", { n: plan.existing_count })}</legend>
                <label className="mr-6 inline-flex items-center gap-2">
                  <input type="radio" name="conflict" checked={conflict === "skip"} onChange={() => setConflict("skip")} /> {t("export.skipExistingFiles")}
                </label>
                <label className="inline-flex items-center gap-2">
                  <input type="radio" name="conflict" checked={conflict === "overwrite"} onChange={() => setConflict("overwrite")} /> {t("common.overwrite")}
                </label>
                <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">{t("export.toGiveUp")}</p>
              </fieldset>
            )}

            {/* 3. warnings (collapsible when there are more than two blocks) */}
            {warnBlocks > 0 && (
              <details className="rounded-md border border-amber-400 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-950/30" open={warnBlocks <= 2} data-testid="plan-splits">
                <summary className="cursor-pointer font-semibold text-amber-800 dark:text-amber-300">
                  <AlertTriangle size={16} aria-hidden className="mr-1 inline" />
                  {t("export.nonBlockingWarningsN", { n: warnBlocks })}
                </summary>
                <div className="mt-2 space-y-3">
                  <SplitWarnings plan={plan} fix={{ pending: fix.isPending, run: (id) => fix.mutate(id) }} />
                  <DestCheckWarnings plan={plan} />
                  {planOnlyWarnings(plan).length > 0 && (
                    <ul className="space-y-0.5 text-sm text-amber-700 dark:text-amber-400" data-testid="plan-warnings">
                      {planOnlyWarnings(plan).map((w, i) => (
                        <li key={i} className="flex items-center gap-1">
                          <AlertTriangle size={14} aria-hidden className="shrink-0" /> {t.msg(w)}
                        </li>
                      ))}
                    </ul>
                  )}
                  <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("export.nonBlockingWarningsYouCan")}</p>
                </div>
              </details>
            )}

            {plan.notes.length > 0 && (
              <div className="rounded-md border border-sky-300 bg-sky-50 p-3 text-sm dark:border-sky-800 dark:bg-sky-950/30" data-testid="plan-notes">
                <div className="font-semibold text-sky-800 dark:text-sky-300">
                  <Info size={16} aria-hidden className="mr-1 inline" />
                  {t("export.planNotes")}
                </div>
                <ul className="mt-1 space-y-0.5 text-sky-900 dark:text-sky-200">
                  {plan.notes.map((n, i) => (
                    <li key={i}>{t.msg(n)}</li>
                  ))}
                </ul>
              </div>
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

      <Section
        step={3}
        title={t("export.run")}
        subtitle={t("export.writingAndVerifying")}
        testId="export-step-3"
        actions={
          <Button variant="primary" icon={Play} disabled={!canStart} onClick={() => (conflict === "overwrite" ? setConfirmOverwrite(true) : start.mutate())}>
            {start.isPending ? t("export.starting") : t("export.startExport")}
          </Button>
        }
        className={plan ? "" : "opacity-70"}
      >
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          {!plan
            ? t("export.computeThePreview")
            : !plan.ok
              ? t("export.fixTheBlocking")
              : plan.existing_count > 0 && conflict === null
                ? t("export.chooseWhatTo")
                : t("export.readyToWriteN", { n: plan.item_count })}
        </p>
      </Section>
      <Section step={4} title={t("common.cleanup")} subtitle={t("export.afterTheExportYouCan")} className="opacity-70" testId="export-step-4">
        <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.availableOnceThe")}</p>
      </Section>

      <PipelineDialog
        request={pipeAlbum !== null ? { album_ids: [pipeAlbum] } : null}
        title={t("workspace.runPipelineTitle", { name: list.find((a) => a.id === pipeAlbum)?.name ?? t("export.albumWord") })}
        onClose={() => setPipeAlbum(null)}
        onApplied={() => {
          toast(t("export.pipelineAppliedRecomputing"));
          preview.mutate(undefined);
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

function RunView({ runId, onNew }: { runId: number; onNew: () => void }) {
  const t = useT();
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
        <Spinner /> {t("common.loading")}
      </p>
    );
  const tot = r.totals;
  const running = r.status === "running";
  const cleaned = r.cleanup ?? report;
  const problems = tot.error > 0 || tot.verify_failed > 0;
  const success = r.status === "done" && !problems;
  const exportedSomething = tot.written + tot.verified + tot.skipped > 0;
  const albumsShown = albumsOpen ?? (running || problems || !success);
  const tone = problems || r.status === "cancelled" || r.status === "interrupted" ? "warn" : success ? "ok" : "info";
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
  ];
  if ((kinds.extra?.total ?? 0) > 0 || (kinds.manifest?.total ?? 0) > 0 || (kinds.checksum?.total ?? 0) > 0)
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
        <div className="card flex flex-wrap items-center gap-3 p-4" data-testid="run-actions">
          {cleaned ? (
            <span className="flex items-center gap-1.5 text-sm font-medium text-green-700 dark:text-green-400">
              <Check size={16} aria-hidden /> {t("export.cleanupDone")}
            </span>
          ) : exportedSomething ? (
            <Button variant="primary" icon={FolderSync} onClick={() => setCleanupOpen(true)}>
              {t("export.cleanUpWorkspace2")}
            </Button>
          ) : (
            <span className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.noExportedFiles")}</span>
          )}
          <Link to="/tools/compare" className="btn" data-testid="go-compare">
            {t("export.compareWithThe")} <ArrowRight size={16} aria-hidden />
          </Link>
          <Button className="ml-auto" onClick={onNew}>
            {t("export.newExport")}
          </Button>
        </div>
      )}

      <Section
        step={3}
        testId="export-step-3"
        title={
          <span className="flex items-center gap-2">
            {success && <Check size={18} aria-hidden className="text-green-700 dark:text-green-400" />}
            {t("export.runTitle", { name: r.profile_name, status: STATUS_LABEL[r.status] ?? r.status })}
          </span>
        }
        subtitle={r.destinations.map((d) => destLabel(d, r.labels)).join(" + ")}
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

      {(r.md5_filled ?? 0) > 0 && (
        <p className="text-sm text-zinc-700 dark:text-zinc-300" data-testid="run-md5-filled">
          {t("export.md5Filled", { n: r.md5_filled ?? 0 })}
        </p>
      )}
      {r.replaygain && r.replaygain.albums.length > 0 && <ReplayGainCard rep={r.replaygain} />}
      {r.media_servers && r.media_servers.servers.length > 0 && <MediaScanCard rep={r.media_servers} />}
      {r.hooks && r.hooks.hooks.length > 0 && <HookCard rep={r.hooks} />}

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

      <Section step={4} title={t("common.cleanup")} subtitle={t("export.removeTheExported")} testId="export-step-4" className={running ? "opacity-70" : ""}>
        {cleaned ? (
          <CleanupReportView report={cleaned} />
        ) : running ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.availableOnceThe")}</p>
        ) : exportedSomething ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">
            {t("export.useCleanUp")}
          </p>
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
          toast(rep.workspace_closed ? t("export.cleanupDoneWorkspace") : t("export.cleanupDone"));
          void qc.invalidateQueries({ queryKey: ["export-run", runId] });
        }}
      />
    </div>
    </DestLabelCtx.Provider>
  );
}

function ExportFlow() {
  const t = useT();
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: ws.data?.status === "loaded" });
  const [runId, setRunId] = useState<number | null>(null);
  const [dismissed, setDismissed] = useState<number | null>(null);
  if (ws.isLoading)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  if (ws.data?.status !== "loaded") {
    return (
      <EmptyState title={t("common.noWorkspaceLoaded")} action={<Link to="/" className="btn btn-primary">{t("common.openAFolder")}</Link>}>
        {t("export.openAFolder")}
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
  const t = useT();
  const search = useSearch({ strict: false }) as { view?: string };
  const navigate = useNavigate();
  const view: "export" | "history" = search.view === "history" ? "history" : "export";
  const setView = (v: "export" | "history") => void navigate({ to: "/export", search: v === "export" ? {} : { view: v } });
  return (
    <div className="space-y-4">
      <PageHeader title={t("common.export")} subtitle={t("export.writeTheWorkspace")} />
      <Segmented
        label={t("export.exportView")}
        idPrefix="export-view"
        value={view}
        onChange={setView}
        items={[
          { value: "export", label: t("common.export") },
          { value: "history", label: t("export.history") },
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

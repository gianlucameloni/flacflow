import { Link, useNavigate } from "@tanstack/react-router";
import { AlertTriangle, AudioLines, Check, Info, Play, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import type { AlbumSummary } from "../api/types";
import { usePersistentState } from "../hooks/usePersistentState";
import { VERDICT_LABEL, albumTitle } from "../lib";
import { fmtNumber, tMsg, useT } from "../i18n";
import { type AlbumStatusModel, type StatusItem, albumStatus } from "./statusModel";
import { Popover, anchorOf, type Anchor } from "./Popover";
import { FindingAction, useKeepAsIs } from "./FindingAction";
import { Badge, type Tone } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { SuggestionBadges, SuggestionLine } from "./Suggestions";

export type Density = "strip" | "cell" | "row";

const TONE: Record<AlbumStatusModel["level"], Tone> = { block: "error", decision: "warn", pending: "info", ready: "ok" };
const ICON = { block: XCircle, decision: AlertTriangle, pending: Play, ready: Check } as const;
const ITEM_TONE = { block: "text-red-700 dark:text-red-400", decision: "text-amber-700 dark:text-amber-400", note: "text-zinc-500 dark:text-zinc-400" } as const;

/** The single status pill of an album: the worst tier. Icon and text, never colour alone. */
export function StatusPill({ model, size = "md" }: { model: AlbumStatusModel; size?: "sm" | "md" }) {
  const I = ICON[model.level];
  return (
    <Badge tone={TONE[model.level]} className={size === "sm" ? "" : "!text-sm"} data-status={model.level} data-testid="status-pill">
      <I size={12} aria-hidden />
      {model.pill}
    </Badge>
  );
}

/** Opens the field of a missing tag: on the album page it selects the album and focuses the field. */
export function useFocusTag(album: AlbumSummary, onFocusTag?: (tag: string) => void) {
  const navigate = useNavigate();
  return (tag: string) => {
    if (onFocusTag) onFocusTag(tag);
    else void navigate({ to: "/album/$albumId", params: { albumId: String(album.id) }, search: { focus: tag } });
  };
}

export function FindingLine({ album, item, focus, context, onApplied, stacked }: {
  album: AlbumSummary;
  item: StatusItem;
  focus?: (tag: string) => void;
  context?: React.ReactNode;
  onApplied?: () => void;
  stacked?: boolean;
}) {
  const t = useT();
  const keep = useKeepAsIs(album);
  const focusTag = useFocusTag(album, focus);
  const Icon = item.tier === "block" ? XCircle : item.tier === "decision" ? AlertTriangle : null;
  return (
    <li className={`gap-x-2 gap-y-1 text-sm ${stacked ? "grid grid-cols-[auto_minmax(0,1fr)] items-start" : "flex flex-wrap items-center"}`} data-testid="status-item" data-tier={item.tier} data-key={item.key}>
      {Icon ? <Icon size={14} aria-hidden className={`shrink-0 ${stacked ? "mt-0.5 " : ""}${ITEM_TONE[item.tier]}`} /> : <span aria-hidden className="w-3.5 shrink-0 text-center text-zinc-400">·</span>}
      <span className="min-w-0 break-words">{context}{item.text}</span>
      {(item.action || item.dismissible) && (
        <div className={stacked ? "col-start-2 flex flex-wrap items-center gap-1" : "contents"}>
          {item.action && <FindingAction album={album} action={item.action} focus={focusTag} onApplied={onApplied} />}
          {item.dismissible && (
            <Button size="sm" variant="ghost" disabled={keep.isPending} title={t("findings.keepAsIsHint")} data-testid="finding-keep" onClick={() => keep.mutate({ key: item.key })}>
              {t("findings.keepAsIs")}
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

/** A finding's text with its «(×N)» count split off, so the count can be shown as a muted suffix. */
function splitCount(text: string): { text: string; count: string | null } {
  const m = /^(.*?)\s*\((×\d+)\)$/.exec(text);
  return m ? { text: m[1]!, count: m[2]! } : { text, count: null };
}

/** A note row in «Album info»: message (+ muted ×N) left, actions right-aligned. */
function NoteRow({ album, item, focus }: { album: AlbumSummary; item: StatusItem; focus: (tag: string) => void }) {
  const t = useT();
  const keep = useKeepAsIs(album);
  const { text, count } = splitCount(item.text);
  return (
    <tr className="align-top max-sm:block" data-testid="status-item" data-tier={item.tier} data-key={item.key}>
      <td className="px-3 py-2 max-sm:block max-sm:pb-0">
        {text}
        {count && <span className="ml-1 text-zinc-500 dark:text-zinc-400">{count}</span>}
      </td>
      <td className="px-3 py-2 text-right max-sm:block">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 sm:justify-end">
          {item.action && <FindingAction album={album} action={item.action} focus={focus} />}
          {item.dismissible && (
            <Button size="sm" variant="ghost" disabled={keep.isPending} title={t("findings.keepAsIsHint")} data-testid="finding-keep" onClick={() => keep.mutate({ key: item.key })}>
              {t("findings.keepAsIs")}
            </Button>
          )}
        </div>
      </td>
    </tr>
  );
}

/** «Kept as is (n)»: the findings the user chose to leave, each with «Restore». */
function KeptList({ album, items, table }: { album: AlbumSummary; items: StatusItem[]; table?: boolean }) {
  const t = useT();
  const keep = useKeepAsIs(album);
  const restore = (it: StatusItem) => (
    <Button size="sm" variant="ghost" disabled={keep.isPending} data-testid="finding-restore" onClick={() => keep.mutate({ key: it.key, restore: true })}>
      {t("findings.restore")}
    </Button>
  );
  if (table)
    return (
      <table className="w-full table-fixed text-sm" data-testid="status-kept">
        <colgroup>
          <col />
          <col className="w-52" />
        </colgroup>
        <tbody className={TBODY}>
          {items.map((it) => (
            <tr key={it.key} className="align-top" data-testid="status-kept-item" data-key={it.key}>
              <td className="px-3 py-2 text-zinc-600 dark:text-zinc-400">{it.text}</td>
              <td className="px-3 py-2 text-right">{restore(it)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  return (
    <ul className="space-y-0.5" data-testid="status-kept">
      {items.map((it) => (
        <li key={it.key} className="flex flex-wrap items-center gap-x-2 gap-y-1" data-testid="status-kept-item" data-key={it.key}>
          <span className="text-zinc-600 dark:text-zinc-400">{it.text}</span>
          {restore(it)}
        </li>
      ))}
    </ul>
  );
}

const TBODY = "divide-y divide-zinc-200 dark:divide-zinc-800";

const MAX_ACTIONS = 3;

function Row({ label, children, mono }: { label: string; children: React.ReactNode; mono?: boolean }) {
  return (
    <tr className="align-top">
      <th scope="row" className="px-3 py-2 text-left font-normal text-zinc-500 dark:text-zinc-400">
        {label}
      </th>
      <td className={`min-w-0 break-words px-3 py-2 ${mono ? "break-all font-mono text-xs" : ""}`}>{children}</td>
    </tr>
  );
}

/** The rows of «Info album»: every fact once, positive states included. */
function Details({ album, model, coverInfo, onSpectrogram, focus }: { album: AlbumSummary; model: AlbumStatusModel; coverInfo?: string; onSpectrogram?: () => void; focus: (tag: string) => void }) {
  const t = useT();
  const i = album.integrity;
  const busy = i.pending + i.running;
  const integrity =
    i.running > 0
      ? t("workspace.checkInProgressN", { done: i.total - busy, total: i.total })
      : i.corrupt > 0
        ? t("status.corruptTracks", { n: i.corrupt })
        : i.error > 0
          ? t("workspace.checkFailedOn", { n: i.error })
          : i.unverifiable > 0
            ? t("workspace.unverifiableMd5Missing", { n: i.unverifiable })
            : i.total > 0 && i.ok === i.total
              ? t("workspace.intactAllFiles")
              : busy > 0
                ? t("workspace.notVerifiedYet")
                : t("workspace.verifiedNOfTotal", { done: i.total - busy, total: i.total });
  const an = album.analysis;
  const verdict = an.suspects > 0 ? (an.worst ?? an.majority) : an.majority;
  const lv = an.levels;
  const levels = [lv.dr != null && t("analysisLevels.dr", { n: lv.dr }), lv.worst_tp_db != null && t("analysisLevels.tpShort", { tp: fmtNumber(lv.worst_tp_db, 1) })].filter(Boolean);
  const sourceFormats = album.source_kind === "lossless" ? album.source_formats.filter((f) => f !== "FLAC") : [];
  const dc = album.dest_check;
  // one fact, one place: what a row above already says is not repeated in the notes
  const rest = model.notes.filter((n) => !["no_cover", "present", "suspect", "int-md5", "no-provider"].includes(n.key));
  return (
    <div className="space-y-4" data-testid="album-details">
      <table className="w-full table-fixed text-sm">
        <colgroup>
          <col className="w-36" />
          <col />
        </colgroup>
        <tbody className={TBODY}>
      <Row label={t("workspace.integrity")}>{integrity}</Row>
      <Row label={t("common.analysis")}>
        {an.running > 0 ? (
          t("workspace.analysisInProgress")
        ) : !verdict || an.done === 0 ? (
          an.na > 0 && an.na === an.total ? t("status.analysisNa") : t("status.notAnalysed")
        ) : (
          <span className="inline-flex flex-wrap items-center gap-x-2">
            {t("status.analysisRow", { verdict: VERDICT_LABEL[verdict] ?? verdict, done: an.done, total: an.total })}
            {onSpectrogram && (
              <button className="link inline-flex items-center gap-1" onClick={onSpectrogram} data-testid="details-spectrogram">
                <AudioLines size={13} aria-hidden /> {t("workspace.spectrogram")}
              </button>
            )}
          </span>
        )}
      </Row>
      {levels.length > 0 && <Row label={t("status.levels")}>{levels.join(" · ")}</Row>}
      <Row label={t("common.cover")}>{coverInfo ?? (album.cover === "file" ? t("workspace.coverFromThe") : t("warning.no_cover"))}</Row>
      <Row label={t("status.source")}>
        {t.msg(album.format)}
        {sourceFormats.length > 0 && ` (${t("status.fromFormat", { format: sourceFormats.join(", ") })})`}
        {album.notes.map((n, k) => (
          <span key={k} className="block text-xs text-zinc-500 dark:text-zinc-400" data-testid="conversion-note-text">
            {t.msg(n)}
          </span>
        ))}
      </Row>
      <Row label={t("status.destination")}>
        {dc && dc.present.length > 0 ? dc.present.map((p) => `${tMsg(p.label)}: ${p.folder}`).join(" · ") : t("status.nothingThere")}
      </Row>
      <Row label={t("common.path")} mono>
        {album.folder_rel}
      </Row>
        </tbody>
      </table>
      {rest.length > 0 && (
        <section>
          <h3 className="mb-1 px-3 text-sm font-semibold">{t("status.notes", { n: rest.length })}</h3>
          <table className="w-full table-fixed text-sm max-sm:block" data-testid="status-notes">
            <colgroup>
              <col />
              <col className="sm:w-[31rem]" />
            </colgroup>
            <tbody className={`${TBODY} max-sm:block`}>
              {rest.map((n) => (
                <NoteRow key={n.key} album={album} item={n} focus={focus} />
              ))}
            </tbody>
          </table>
        </section>
      )}
      {model.kept.length > 0 && (
        <section>
          <h3 className="mb-1 px-3 text-sm font-semibold">{t("findings.kept", { n: model.kept.length })}</h3>
          <KeptList album={album} items={model.kept} table />
        </section>
      )}
    </div>
  );
}

/** «ⓘ Info album»: a dialog with the facts of the album (integrity, analysis, cover, source, destination, notes, kept findings). */
export function AlbumInfo({ album, coverInfo, onSpectrogram, onFocusTag }: { album: AlbumSummary; coverInfo?: string; onSpectrogram?: () => void; onFocusTag?: (tag: string) => void }) {
  const t = useT();
  const model = albumStatus(album);
  const focus = useFocusTag(album, onFocusTag);
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);
  return (
    <>
      <button type="button" className="link inline-flex items-center gap-1 text-sm" aria-haspopup="dialog" aria-expanded={open} data-testid="details-toggle" onClick={() => setOpen(true)}>
        <Info size={14} aria-hidden /> {t("status.albumInfo")}
      </button>
      <Dialog
        open={open}
        onClose={close}
        size="lg"
        title={t("status.albumInfo")}
        subtitle={albumTitle(album)}
        footer={
          <Button onClick={close} data-testid="details-close">
            {t("common.close")}
          </Button>
        }
      >
        {album.coverage && <details className="mb-3 text-sm" open={album.coverage.rows.some(r => r.state === "partial") || undefined}>
          <summary>{t("trackCoverage.title")}</summary>
          <p>{t("trackCoverage.discs", { before: album.coverage.discs.join(", ") || "–", now: album.coverage.current_discs.join(", ") || "–" })}</p>
          {album.coverage.store_count && <p>{t("trackCoverage.storeCount", { local: album.track_count, declared: album.coverage.store_count })}</p>}
          {album.coverage.store_duration && <p>{t("trackCoverage.storeDuration", { local: Math.round(album.duration), declared: album.coverage.store_duration })}</p>}
          {!!album.coverage.different_duration?.length && <p>{t("trackCoverage.timings", { n: album.coverage.different_duration.length })}</p>}
          {album.coverage.rows.map(row => <div key={row.disc} className="mt-2">
            <strong>{t("trackCoverage.row", { disc: row.disc, n: row.count })} · {t(`trackCoverage.${row.state}` as const)}</strong>
            <p>{t("trackCoverage.totals", { before: row.original.join(", ") || "–", now: row.current.join(", ") || "–" })}</p>
            {row.continuous && <p>{t("trackCoverage.continuous")}</p>}
            {row.missing.length > 0 && <p>{t("trackCoverage.missing", { numbers: row.missing.join(", ") })}</p>}
          </div>)}
        </details>}
        {/* a finding's action (focus a field, open a review) leaves the dialog: it is modal, so it must not stay over what the action opens */}
        <div onClick={(e) => (e.target as HTMLElement).closest('[data-testid^="finding-action"]') && close()}>
          <Details
            album={album}
            model={model}
            coverInfo={coverInfo}
            focus={(tag) => {
              close();
              focus(tag);
            }}
            onSpectrogram={
              onSpectrogram &&
              (() => {
                close();
                onSpectrogram();
              })
            }
          />
        </div>
      </Dialog>
    </>
  );
}

const STRIP_TINT = {
  block: "border-red-300 bg-red-50 dark:border-red-900 dark:bg-red-950/30",
  decision: "border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/30",
  none: "border-zinc-200 bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900",
} as const;

/**
 * «To review» (DESIGN 18.12): blocks and decisions first, then suggestions (labelled, never counted), at most three
 * lines then «+N more». «hide» collapses it to one summary line (remembered per user); a selection collapses it too.
 * With nothing to review it is a single line: ready for the export, or the rules still to apply.
 */
function ReviewStrip({ album, onFocusTag, selectionActive }: { album: AlbumSummary; onFocusTag?: (tag: string) => void; selectionActive?: boolean }) {
  const t = useT();
  const model = albumStatus(album);
  const focus = useFocusTag(album, onFocusTag);
  const [hidden, setHidden] = usePersistentState("flacflow.reviewStrip.hidden", false);
  const [peek, setPeek] = useState(false); // «show» while a selection keeps the strip collapsed
  const [all, setAll] = useState(false);
  useEffect(() => setPeek(false), [selectionActive]);
  const actions = [...model.block, ...model.decision]; // while pending only the pipeline-independent decisions are left (statusModel)
  const lines: ({ kind: "finding" | "suggestion"; item: StatusItem })[] = [
    ...actions.map((item) => ({ kind: "finding" as const, item })),
    ...model.suggestions.map((item) => ({ kind: "suggestion" as const, item })),
  ];

  if (lines.length === 0) {
    if (model.level === "pending")
      return (
        <div className="flex flex-wrap items-center gap-2 rounded-control border border-sky-200 bg-sky-50 px-3 py-1.5 text-sm dark:border-sky-900 dark:bg-sky-950/30" data-testid="review-ok" data-status="pending">
          <Play size={14} aria-hidden className="text-sky-700 dark:text-sky-400" />
          <span className="font-medium">{t("status.rulesPending")}</span>
          <span className="text-zinc-600 dark:text-zinc-400">{t("status.rulesPendingHint")}</span>
        </div>
      );
    return (
      <div className="flex items-center gap-2 rounded-control border border-green-200 bg-green-50 px-3 py-1.5 text-sm dark:border-green-900 dark:bg-green-950/30" data-testid="review-ok" data-status="ready">
        <Check size={14} aria-hidden className="text-green-700 dark:text-green-400" />
        <span className="font-medium text-green-800 dark:text-green-300">{t("status.ready")}</span>
      </div>
    );
  }

  const n = actions.length;
  const tint = model.block.length > 0 ? STRIP_TINT.block : n > 0 ? STRIP_TINT.decision : STRIP_TINT.none;
  const HeadIcon = model.block.length > 0 ? XCircle : AlertTriangle;
  const collapsed = selectionActive ? !peek : hidden;
  const title = n > 0 ? t("status.toReview", { n }) : t("status.suggestions");
  const toggle = (
    <button
      type="button"
      className="link ml-auto shrink-0 text-xs"
      aria-expanded={!collapsed}
      data-testid="strip-toggle"
      onClick={() => (selectionActive ? setPeek(!peek) : setHidden(!hidden))}
    >
      {collapsed ? t("status.show") : t("status.hide")}
    </button>
  );
  const head = (
    <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-700 dark:text-zinc-300" data-testid="strip-head" data-tier={model.block.length > 0 ? "block" : n > 0 ? "decision" : "note"}>
      {n > 0 && <HeadIcon size={14} aria-hidden className={model.block.length > 0 ? ITEM_TONE.block : ITEM_TONE.decision} />}
      <span className="shrink-0">{title}</span>
      {collapsed && <span className="min-w-0 truncate font-normal normal-case tracking-normal text-zinc-600 dark:text-zinc-400" data-testid="strip-summary">· {lines.map((l) => l.item.text).join(", ")}</span>}
      {toggle}
    </div>
  );
  const shown = all ? lines : lines.slice(0, MAX_ACTIONS);
  return (
    <div className={`space-y-1.5 rounded-control border px-3 py-2 ${tint}`} data-testid="review-strip" data-collapsed={collapsed ? "1" : undefined} data-count={n}>
      {head}
      {!collapsed && (
        <ul className="space-y-1.5" data-testid="status-actions">
          {shown.map((l) =>
            l.kind === "finding" ? <FindingLine key={l.item.key} album={album} item={l.item} focus={focus} /> : <SuggestionLine key={l.item.key} album={album} item={l.item} />,
          )}
          {!all && lines.length > MAX_ACTIONS && (
            <li>
              <button className="link text-sm" onClick={() => setAll(true)} data-testid="status-more">
                {t("status.moreItems", { n: lines.length - MAX_ACTIONS })}
              </button>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/**
 * One status for an album in three densities: the «To review» strip of the album page, the Status column of the list
 * (pill + popover) and the Export rows (pill with a tooltip). The pill counts only what needs the user; the facts
 * live in «Info album».
 */
export function AlbumStatus({
  album,
  density,
  onFocusTag,
  selectionActive,
}: {
  album: AlbumSummary;
  density: Density;
  onFocusTag?: (tag: string) => void;
  /** strip: something is selected in the grid, so the strip shows one line */
  selectionActive?: boolean;
}) {
  return density === "strip" ? <ReviewStrip album={album} onFocusTag={onFocusTag} selectionActive={selectionActive} /> : <PillStatus album={album} density={density} onFocusTag={onFocusTag} />;
}

function PillStatus({ album, density, onFocusTag }: { album: AlbumSummary; density: "cell" | "row"; onFocusTag?: (tag: string) => void }) {
  const t = useT();
  const model = albumStatus(album);
  const focus = useFocusTag(album, onFocusTag);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const popoverNotes = [...model.suggestions, ...model.notes]; // the popover is a compact list: suggestions stay with the notes there
  const actions = [...model.block, ...model.decision]; // while pending only the pipeline-independent decisions are left (statusModel)

  if (density === "row") {
    const tip = [model.pill, ...actions.map((a) => a.text)].join("\n");
    return (
      <span title={tip} data-testid="album-status">
        <StatusPill model={model} size="sm" />
      </span>
    );
  }

  if (density === "cell") {
    const name = albumTitle(album);
    return (
      <span className="inline-flex items-center gap-1">
        <button className="rounded-full" aria-haspopup="dialog" aria-label={`${model.pill} · ${t("status.showItems", { name })}`} onClick={(e) => setAnchor(anchorOf(e.currentTarget))} data-testid="album-status">
          <StatusPill model={model} size="sm" />
        </button>
        <SuggestionBadges album={album} items={model.suggestions} />
        {anchor && (
          <Popover role="dialog" anchor={anchor} onClose={() => setAnchor(null)} className="w-80 space-y-2 p-3" label={name}>
            {model.level === "pending" && <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("status.rulesPendingHint")}</p>}
            {actions.length > 0 && (
              <ul className="space-y-1.5">
                {actions.map((it) => (
                  <FindingLine key={it.key} album={album} item={it} focus={focus} />
                ))}
              </ul>
            )}
            {actions.length === 0 && model.level === "ready" && <p className="text-sm">{t("status.ready")}</p>}
            {popoverNotes.length > 0 && (
              <details className="text-sm">
                <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("status.notes", { n: popoverNotes.length })}</summary>
                <ul className="mt-1 space-y-1 text-zinc-600 dark:text-zinc-400">
                  {popoverNotes.map((n) => (
                    <FindingLine key={n.key} album={album} item={n} focus={focus} />
                  ))}
                </ul>
              </details>
            )}
            {model.kept.length > 0 && (
              <details className="text-sm">
                <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("findings.kept", { n: model.kept.length })}</summary>
                <div className="mt-1">
                  <KeptList album={album} items={model.kept} />
                </div>
              </details>
            )}
            <div className="border-t border-zinc-200 pt-2 text-sm dark:border-zinc-700">
              <Link to="/album/$albumId" params={{ albumId: String(album.id) }} className="link" data-testid="status-open-album" onClick={() => setAnchor(null)}>
                {t("status.openAlbum")} →
              </Link>
            </div>
          </Popover>
        )}
      </span>
    );
  }

  return null;
}

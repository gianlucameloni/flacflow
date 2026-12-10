import { Link, useNavigate } from "@tanstack/react-router";
import { AlertTriangle, AudioLines, Check, ChevronDown, ChevronRight, Play, XCircle } from "lucide-react";
import { useState } from "react";
import type { AlbumSummary } from "../api/types";
import { usePersistentState } from "../hooks/usePersistentState";
import { VERDICT_LABEL, albumTitle } from "../lib";
import { fmtNumber, tMsg, useT } from "../i18n";
import { type AlbumStatusModel, type StatusItem, albumStatus } from "./statusModel";
import { Popover, anchorOf, type Anchor } from "./Popover";
import { FindingAction, useKeepAsIs } from "./FindingAction";
import { Badge, type Tone } from "./ui/Badge";
import { Button } from "./ui/Button";
import { SuggestionBadges, SuggestionsList } from "./Suggestions";

export type Density = "card" | "cell" | "row";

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

function ItemLine({ album, item, focus }: { album: AlbumSummary; item: StatusItem; focus: (tag: string) => void }) {
  const t = useT();
  const keep = useKeepAsIs(album);
  const Icon = item.tier === "block" ? XCircle : item.tier === "decision" ? AlertTriangle : null;
  return (
    <li className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm" data-testid="status-item" data-tier={item.tier} data-key={item.key}>
      {Icon ? <Icon size={14} aria-hidden className={`shrink-0 ${ITEM_TONE[item.tier]}`} /> : <span aria-hidden className="w-3.5 shrink-0 text-center text-zinc-400">·</span>}
      <span className="min-w-0">{item.text}</span>
      {item.action && <FindingAction album={album} action={item.action} focus={focus} />}
      {item.dismissible && (
        <Button size="sm" variant="ghost" disabled={keep.isPending} title={t("findings.keepAsIsHint")} data-testid="finding-keep" onClick={() => keep.mutate({ key: item.key })}>
          {t("findings.keepAsIs")}
        </Button>
      )}
    </li>
  );
}

/** «Kept as is (n)»: the findings the user chose to leave, each with «Restore». */
function KeptList({ album, items }: { album: AlbumSummary; items: StatusItem[] }) {
  const t = useT();
  const keep = useKeepAsIs(album);
  return (
    <ul className="space-y-0.5" data-testid="status-kept">
      {items.map((it) => (
        <li key={it.key} className="flex flex-wrap items-center gap-x-2 gap-y-1" data-testid="status-kept-item" data-key={it.key}>
          <span className="text-zinc-600 dark:text-zinc-400">{it.text}</span>
          <Button size="sm" variant="ghost" disabled={keep.isPending} data-testid="finding-restore" onClick={() => keep.mutate({ key: it.key, restore: true })}>
            {t("findings.restore")}
          </Button>
        </li>
      ))}
    </ul>
  );
}

const MAX_ACTIONS = 3;

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[7rem_minmax(0,1fr)] gap-x-3 text-sm">
      <dt className="text-zinc-500 dark:text-zinc-400">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

/** «Dettagli»: plain rows, closed by default, remembered. Every fact once, positive states included. */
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
  const sourceFormats = album.source_formats.filter((f) => f !== "FLAC");
  const dc = album.dest_check;
  // one fact, one place: what a row above already says is not repeated in the notes
  const rest = model.notes.filter((n) => !["no_cover", "present", "suspect", "int-md5", "no-provider"].includes(n.key));
  return (
    <dl className="space-y-1.5 border-t border-zinc-200 pt-3 dark:border-zinc-700" data-testid="album-details">
      <Row label={t("workspace.integrity")}>{integrity}</Row>
      <Row label={t("common.analysis")}>
        {an.running > 0 ? (
          t("workspace.analysisInProgress")
        ) : !verdict || an.done === 0 ? (
          t("status.notAnalysed")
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
      <Row label={t("common.path")}>
        <span className="font-mono text-xs">{album.folder_rel}</span>
      </Row>
      {rest.length > 0 && (
        <Row label={t("status.notes", { n: rest.length })}>
          <ul className="space-y-0.5" data-testid="status-notes">
            {rest.map((n) => (
              <ItemLine key={n.key} album={album} item={n} focus={focus} />
            ))}
          </ul>
        </Row>
      )}
      {model.kept.length > 0 && (
        <Row label={t("findings.kept", { n: model.kept.length })}>
          <KeptList album={album} items={model.kept} />
        </Row>
      )}
    </dl>
  );
}

/**
 * One status for an album in three densities: the album page card, the Status column of the list (pill + popover)
 * and the Export rows (pill with a tooltip). The pill counts only what needs the user; notes live in Details.
 */
export function AlbumStatus({
  album,
  density,
  onFocusTag,
  coverInfo,
  onSpectrogram,
}: {
  album: AlbumSummary;
  density: Density;
  onFocusTag?: (tag: string) => void;
  coverInfo?: string;
  onSpectrogram?: () => void;
}) {
  const t = useT();
  const model = albumStatus(album);
  const focus = useFocusTag(album, onFocusTag);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const [open, setOpen] = usePersistentState("flacflow.albumDetails", false);
  const [all, setAll] = useState(false);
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
        <button className="rounded-full" aria-haspopup="dialog" aria-label={t("status.showItems", { name })} onClick={(e) => setAnchor(anchorOf(e.currentTarget))} data-testid="album-status">
          <StatusPill model={model} size="sm" />
        </button>
        <SuggestionBadges album={album} items={model.suggestions} />
        {anchor && (
          <Popover anchor={anchor} onClose={() => setAnchor(null)} className="w-80 space-y-2 p-3" label={name}>
            {model.level === "pending" && <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("status.pipelinePendingHint")}</p>}
            {actions.length > 0 && (
              <ul className="space-y-1.5">
                {actions.map((it) => (
                  <ItemLine key={it.key} album={album} item={it} focus={focus} />
                ))}
              </ul>
            )}
            {actions.length === 0 && model.level === "ready" && <p className="text-sm">{t("status.ready")}</p>}
            {popoverNotes.length > 0 && (
              <details className="text-sm">
                <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("status.notes", { n: popoverNotes.length })}</summary>
                <ul className="mt-1 space-y-1 text-zinc-600 dark:text-zinc-400">
                  {popoverNotes.map((n) => (
                    <ItemLine key={n.key} album={album} item={n} focus={focus} />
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

  const shown = all ? actions : actions.slice(0, MAX_ACTIONS);
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <div className="space-y-2" data-testid="album-status">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill model={model} />
        {model.level === "pending" && <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("status.pipelinePendingHint")}</span>}
      </div>
      {shown.length > 0 && (
        <ul className="space-y-1.5" data-testid="status-actions">
          {shown.map((it) => (
            <ItemLine key={it.key} album={album} item={it} focus={focus} />
          ))}
          {!all && actions.length > MAX_ACTIONS && (
            <li>
              <button className="link text-sm" onClick={() => setAll(true)} data-testid="status-more">
                {t("status.moreItems", { n: actions.length - MAX_ACTIONS })}
              </button>
            </li>
          )}
        </ul>
      )}
      {model.suggestions.length > 0 && <SuggestionsList album={album} items={model.suggestions} />}
      <button className="inline-flex items-center gap-1 text-sm font-medium text-zinc-600 dark:text-zinc-300" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="details-toggle">
        <Chevron size={14} aria-hidden /> {t("status.details")}
      </button>
      {open && <Details album={album} model={model} coverInfo={coverInfo} onSpectrogram={onSpectrogram} focus={focus} />}
    </div>
  );
}

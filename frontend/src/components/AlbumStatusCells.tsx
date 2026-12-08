import { AlertTriangle, Loader2, Minus } from "lucide-react";
import { useState } from "react";
import type { AlbumSummary } from "../api/types";
import { heuristicNote, INTEGRITY_LABEL, VERDICT_LABEL, isSuspectVerdict } from "../lib";
import { DestCheckBadges } from "./AlbumBadges";
import { Popover, anchorOf, type Anchor } from "./Popover";
import { IntegrityIcon, VerdictIcon } from "./StatusIcons";
import { FixButton, albumWarningItems } from "./WarningChips";
import { Badge } from "./ui/Badge";
import { useT } from "../i18n";

const cell = "inline-flex items-center gap-1 whitespace-nowrap text-xs";
const muted = "text-zinc-500 dark:text-zinc-400";

/** Integrity of an album as icon (+ count when there is a problem); the full text is the tooltip. */
export function IntegrityCompact({ a }: { a: AlbumSummary }) {
  const t = useT();
  const i = a.integrity;
  const busy = i.pending + i.running;
  let status = "pending";
  let text = t("workspace.notVerifiedYet");
  let count = 0;
  if (i.running > 0) (status = "running"), (text = t("workspace.checkInProgressN", { done: i.total - busy, total: i.total }));
  else if (i.corrupt > 0) (status = "corrupt"), (count = i.corrupt), (text = t("workspace.corruptExportBlocked", { n: i.corrupt }));
  else if (i.error > 0) (status = "error"), (count = i.error), (text = t("workspace.checkFailedOn", { n: i.error }));
  else if (i.unverifiable > 0) (status = "unverifiable"), (count = i.unverifiable), (text = t("workspace.unverifiableMd5Missing", { n: i.unverifiable }));
  else if (i.total > 0 && i.ok === i.total) (status = "ok"), (text = t("workspace.intactAllFiles"));
  else if (busy < i.total) text = t("workspace.verifiedNOfTotal", { done: i.total - busy, total: i.total });
  return (
    <span className={cell} title={text} data-integrity={status} data-testid="integrity-compact">
      <IntegrityIcon status={status} />
      {count > 0 && <span className="tabular-nums">{count}</span>}
      <span className="sr-only">{INTEGRITY_LABEL[status] ?? status}: {text}</span>
    </span>
  );
}

export function AnalysisCompact({ a }: { a: AlbumSummary }) {
  const t = useT();
  const an = a.analysis;
  if (an.running > 0)
    return (
      <span className={cell} title={t("common.spectralAnalysisIn")} data-analysis="busy">
        <Loader2 size={14} aria-hidden className="animate-spin text-sky-700 dark:text-sky-400" />
        <span className="sr-only">{t("workspace.analysisInProgress")}</span>
      </span>
    );
  const verdict = an.suspects > 0 ? (an.worst ?? an.majority) : an.majority;
  if (an.done === 0 || !verdict)
    return (
      <span className={`${cell} ${muted}`} title={t("workspace.notAnalysed")} data-analysis="pending">
        <Minus size={14} aria-hidden />
        <span className="sr-only">{t("workspace.notAnalysed")}</span>
      </span>
    );
  const suspect = isSuspectVerdict(verdict);
  return (
    <span className={cell} title={`${VERDICT_LABEL[verdict]}${suspect ? ` (${t("workspace.tracksOfTotal", { n: an.suspects, total: an.total })})` : an.done < an.total ? ` (${t("workspace.analysedNOfTotal", { done: an.done, total: an.total })})` : ""}. ${heuristicNote()}`} data-analysis={verdict}>
      <VerdictIcon verdict={verdict} />
      {suspect && <span className="tabular-nums">{an.suspects}</span>}
      <span className="sr-only">{VERDICT_LABEL[verdict]}</span>
    </span>
  );
}

/** Counter of warnings; the click lists them in a popover. */
export function WarningsCompact({ a }: { a: AlbumSummary }) {
  const t = useT();
  const items = albumWarningItems(a);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  if (items.length === 0)
    return (
      <span className={`${cell} ${muted}`} title={t("workspace.noWarnings")}>
        <Minus size={14} aria-hidden />
        <span className="sr-only">{t("workspace.noWarnings")}</span>
      </span>
    );
  const error = items.some((i) => i.tone === "error");
  return (
    <>
      <button className="rounded-full" aria-haspopup="menu" aria-label={t("workspace.warningsShowList", { n: items.length })} onClick={(e) => setAnchor(anchorOf(e.currentTarget))} data-testid="warnings-compact">
        <Badge tone={error ? "error" : "warn"}>
          <AlertTriangle size={12} aria-hidden />
          {items.length}
        </Badge>
      </button>
      {anchor && (
        <Popover anchor={anchor} onClose={() => setAnchor(null)} className="w-80 p-3" label={t("workspace.warningsOf", { name: a.name ?? a.folder_name })}>
          <ul className="space-y-1.5 text-sm">
            {items.map((i) => (
              <li key={i.key} className="flex items-start gap-1.5">
                <AlertTriangle size={14} aria-hidden className={`mt-0.5 shrink-0 ${i.tone === "error" ? "text-red-700 dark:text-red-400" : i.tone === "warn" ? "text-amber-700 dark:text-amber-400" : "text-zinc-500"}`} />
                <span className="min-w-0 flex-1">
                  {i.text}
                  {i.fix && (
                    <span className="mt-1 block">
                      <FixButton album={a} fix={i.fix} />
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </Popover>
      )}
    </>
  );
}

/** Destination check of an album (DESIGN 14.3) in the table: nothing, or the warning badges. */
export function DestCheckCompact({ a }: { a: AlbumSummary }) {
  const t = useT();
  if (!a.dest_check)
    return (
      <span className={`${cell} ${muted}`} title={t("workspace.noConflictsFound")} data-testid="export-compact">
        <Minus size={14} aria-hidden />
        <span className="sr-only">{t("workspace.noWarnings")}</span>
      </span>
    );
  return (
    <span className="inline-flex flex-col items-start gap-0.5" data-testid="export-compact">
      <DestCheckBadges check={a.dest_check} />
    </span>
  );
}

import { AlertTriangle, Check, Loader2, Minus, PencilLine } from "lucide-react";
import { useState } from "react";
import type { AlbumSummary } from "../api/types";
import { HEURISTIC_NOTE, INTEGRITY_LABEL, VERDICT_LABEL, fmtDateTime, fmtDay, isSuspectVerdict, plural } from "../lib";
import { Popover, anchorOf, type Anchor } from "./Popover";
import { IntegrityIcon, VerdictIcon } from "./StatusIcons";
import { FixButton, albumWarningItems } from "./WarningChips";
import { Badge } from "./ui/Badge";

const cell = "inline-flex items-center gap-1 whitespace-nowrap text-xs";
const muted = "text-zinc-500 dark:text-zinc-400";

/** Integrity of an album as icon (+ count when there is a problem); the full text is the tooltip. */
export function IntegrityCompact({ a }: { a: AlbumSummary }) {
  const i = a.integrity;
  const busy = i.pending + i.running;
  let status = "pending";
  let text = "Non ancora verificato";
  let count = 0;
  if (i.running > 0) (status = "running"), (text = `Verifica in corso: ${i.total - busy}/${i.total}`);
  else if (i.corrupt > 0) (status = "corrupt"), (count = i.corrupt), (text = `${plural(i.corrupt, "traccia corrotta", "tracce corrotte")}: l'export è bloccato (si può forzare per singola traccia)`);
  else if (i.error > 0) (status = "error"), (count = i.error), (text = `Controllo non riuscito su ${plural(i.error, "traccia", "tracce")}`);
  else if (i.unverifiable > 0) (status = "unverifiable"), (count = i.unverifiable), (text = `${plural(i.unverifiable, "traccia non verificabile", "tracce non verificabili")}: MD5 assente nello STREAMINFO`);
  else if (i.total > 0 && i.ok === i.total) (status = "ok"), (text = "Integro: tutti i file superano flac -t");
  else if (busy < i.total) text = `Verificate ${i.total - busy} tracce su ${i.total}`;
  return (
    <span className={cell} title={text} data-integrity={status} data-testid="integrity-compact">
      <IntegrityIcon status={status} />
      {count > 0 && <span className="tabular-nums">{count}</span>}
      <span className="sr-only">{INTEGRITY_LABEL[status] ?? status}: {text}</span>
    </span>
  );
}

export function AnalysisCompact({ a }: { a: AlbumSummary }) {
  const an = a.analysis;
  if (an.running > 0)
    return (
      <span className={cell} title="Analisi spettrale in corso" data-analysis="busy">
        <Loader2 size={14} aria-hidden className="animate-spin text-sky-700 dark:text-sky-400" />
        <span className="sr-only">Analisi in corso</span>
      </span>
    );
  const verdict = an.suspects > 0 ? (an.worst ?? an.majority) : an.majority;
  if (an.done === 0 || !verdict)
    return (
      <span className={`${cell} ${muted}`} title="Non analizzato" data-analysis="pending">
        <Minus size={14} aria-hidden />
        <span className="sr-only">Non analizzato</span>
      </span>
    );
  const suspect = isSuspectVerdict(verdict);
  return (
    <span className={cell} title={`${VERDICT_LABEL[verdict]}${suspect ? ` (${plural(an.suspects, "traccia", "tracce")} su ${an.total})` : an.done < an.total ? ` (${an.done}/${an.total} analizzate)` : ""}. ${HEURISTIC_NOTE}`} data-analysis={verdict}>
      <VerdictIcon verdict={verdict} />
      {suspect && <span className="tabular-nums">{an.suspects}</span>}
      <span className="sr-only">{VERDICT_LABEL[verdict]}</span>
    </span>
  );
}

/** Counter of warnings; the click lists them in a popover. */
export function WarningsCompact({ a }: { a: AlbumSummary }) {
  const items = albumWarningItems(a);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  if (items.length === 0)
    return (
      <span className={`${cell} ${muted}`} title="Nessun avviso">
        <Minus size={14} aria-hidden />
        <span className="sr-only">Nessun avviso</span>
      </span>
    );
  const error = items.some((i) => i.tone === "error");
  return (
    <>
      <button className="rounded-full" aria-haspopup="menu" aria-label={`${plural(items.length, "avviso", "avvisi")}: mostra l'elenco`} onClick={(e) => setAnchor(anchorOf(e.currentTarget))} data-testid="warnings-compact">
        <Badge tone={error ? "error" : "warn"}>
          <AlertTriangle size={12} aria-hidden />
          {items.length}
        </Badge>
      </button>
      {anchor && (
        <Popover anchor={anchor} onClose={() => setAnchor(null)} className="w-80 p-3" label={`Avvisi di ${a.name ?? a.folder_name}`}>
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

export function ExportCompact({ a }: { a: AlbumSummary }) {
  const since = a.modified_since_export ?? 0;
  if (!a.exported)
    return (
      <span className={`${cell} ${muted}`} title="Mai esportato" data-testid="export-compact">
        <Minus size={14} aria-hidden />
        <span className="sr-only">Mai esportato</span>
      </span>
    );
  return (
    <span className="inline-flex flex-col gap-0.5" data-testid="export-compact">
      <span className={cell} title={`Ultimo export: ${fmtDateTime(a.exported.at)} (${a.exported.tracks}/${a.track_count} tracce)`} data-testid="album-exported">
        <Check size={14} aria-hidden className="text-green-700 dark:text-green-400" />
        {fmtDay(a.exported.at)}
        {a.exported.tracks < a.track_count && <span className={muted}>({a.exported.tracks}/{a.track_count})</span>}
      </span>
      {since > 0 && (
        <span className={`${cell} text-amber-700 dark:text-amber-400`} title="Modifiche ai tag fatte dopo l'ultimo export">
          <PencilLine size={12} aria-hidden />
          {since} {since === 1 ? "modificata" : "modificate"} dopo
        </span>
      )}
    </span>
  );
}

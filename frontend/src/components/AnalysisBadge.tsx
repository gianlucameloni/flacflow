import { CircleAlert, Loader2 } from "lucide-react";
import type { ReactElement } from "react";
import type { AlbumAnalysis, TrackAnalysis, Verdict } from "../api/types";
import {
  ANALYSIS_STATUS_LABEL,
  CONFIDENCE_LABEL,
  HEURISTIC_NOTE,
  VERDICT_BADGE,
  VERDICT_LABEL,
  VERDICT_TONE,
  formatKhz,
} from "../lib";
import { VerdictIcon } from "./StatusIcons";
import { Badge } from "./ui/Badge";

const SUSPECTS: Verdict[] = ["lossy_source", "upsampled", "fake_24bit"];
const TIPS: Record<string, string> = {
  hires_ok: "Contenuto spettrale oltre i 22–24 kHz: coerente con un vero hi-res.",
  cd_ok: "Contenuto fino a circa 20 kHz o più: coerente con una sorgente CD senza tagli.",
  inconclusive: "Materiale troppo quieto o povero di alte frequenze per un giudizio.",
  upsampled: "Taglio netto a circa 20–24 kHz in un file a 88,2 kHz o più: probabile conversione da 44,1/48 kHz.",
  lossy_source: "Taglio netto a circa 16–20 kHz: tipico del filtro passa-basso di MP3/AAC.",
  fake_24bit: "Gli 8 bit meno significativi sono sempre a zero: probabile 16 bit imbottito a 24.",
};

/** Album-list badges for the spectral analysis (suspect findings first, else the majority verdict). */
export function AnalysisBadge({ analysis }: { analysis: AlbumAnalysis }) {
  const busy = analysis.running;
  const bits: ReactElement[] = [];
  const n = analysis.done;
  for (const v of SUSPECTS) {
    const c = analysis.by_finding[v] ?? 0;
    if (c > 0)
      bits.push(
        <Badge key={v} tone={VERDICT_TONE[v]} data-analysis={v} title={`${TIPS[v]} (${c} tracce su ${analysis.total}). ${HEURISTIC_NOTE}`}>
          <VerdictIcon verdict={v} />
          {VERDICT_BADGE[v]} {c < analysis.total ? `${c}/${analysis.total}` : ""}
        </Badge>,
      );
  }
  if (bits.length === 0 && n > 0 && analysis.majority) {
    const v = analysis.majority;
    const partial = n < analysis.total ? ` (${n}/${analysis.total})` : "";
    bits.push(
      <Badge key="m" tone={VERDICT_TONE[v]} data-analysis={v} title={`${TIPS[v]} ${HEURISTIC_NOTE}`}>
        <VerdictIcon verdict={v} />
        {VERDICT_BADGE[v]}
        {partial}
      </Badge>,
    );
  }
  if (busy > 0)
    bits.push(
      <Badge key="b" tone="info" data-analysis="busy" title="Analisi spettrale in corso">
        <Loader2 size={12} aria-hidden className="animate-spin" />
        analisi
      </Badge>,
    );
  return <>{bits}</>;
}

/** Grid cell: verdict icon + label + cutoff. */
export function AnalysisCell({ analysis }: { analysis: TrackAnalysis }) {
  if (analysis.status !== "done" || !analysis.data) {
    return (
      <span className="flex items-center gap-1.5 truncate text-xs text-zinc-500 dark:text-zinc-400" title={analysis.message ?? ANALYSIS_STATUS_LABEL[analysis.status]} data-analysis={analysis.status}>
        {analysis.status === "running" && <Loader2 size={14} aria-hidden className="shrink-0 animate-spin" />}
        {analysis.status === "error" && <CircleAlert size={14} aria-hidden className="shrink-0 text-red-700 dark:text-red-400" />}
        <span className="truncate">{ANALYSIS_STATUS_LABEL[analysis.status]}</span>
      </span>
    );
  }
  const d = analysis.data;
  const title = `${VERDICT_LABEL[d.verdict]} (confidenza ${CONFIDENCE_LABEL[d.confidence]})\n${d.explanation}`;
  return (
    <span className="flex items-center gap-1.5 truncate text-xs" title={title} data-analysis={d.verdict}>
      <VerdictIcon verdict={d.verdict} />
      <span className="truncate">
        {d.cutoff_hz != null ? formatKhz(d.cutoff_hz) : VERDICT_LABEL[d.verdict]}
        {d.findings.includes("fake_24bit") && d.verdict !== "fake_24bit" ? " · 24b?" : ""}
        {d.verdict === "fake_24bit" ? " · 16 bit" : ""}
      </span>
    </span>
  );
}

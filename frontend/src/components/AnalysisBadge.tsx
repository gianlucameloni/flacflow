import { CircleAlert, Loader2 } from "lucide-react";
import type { ReactElement } from "react";
import type { AlbumAnalysis, TrackAnalysis, Verdict } from "../api/types";
import {
  ANALYSIS_STATUS_LABEL,
  CONFIDENCE_LABEL,
  heuristicNote,
  VERDICT_BADGE,
  VERDICT_LABEL,
  VERDICT_TONE,
  formatKhz,
} from "../lib";
import { VerdictIcon } from "./StatusIcons";
import { Badge } from "./ui/Badge";
import { labelMap, useT } from "../i18n";

const SUSPECTS: Verdict[] = ["lossy_source", "upsampled", "fake_24bit"];
const TIPS = labelMap("verdictTip");

/** Album-list badges for the spectral analysis (suspect findings first, else the majority verdict). */
export function AnalysisBadge({ analysis }: { analysis: AlbumAnalysis }) {
  const t = useT();
  const busy = analysis.running;
  const bits: ReactElement[] = [];
  const n = analysis.done;
  for (const v of SUSPECTS) {
    const c = analysis.by_finding[v] ?? 0;
    if (c > 0)
      bits.push(
        <Badge key={v} tone={VERDICT_TONE[v]} data-analysis={v} title={`${TIPS[v]} (${t("workspace.tracksOfTotal", { n: c, total: analysis.total })}). ${heuristicNote()}`}>
          <VerdictIcon verdict={v} />
          {VERDICT_BADGE[v]} {c < analysis.total ? `${c}/${analysis.total}` : ""}
        </Badge>,
      );
  }
  if (bits.length === 0 && n > 0 && analysis.majority) {
    const v = analysis.majority;
    const partial = n < analysis.total ? ` (${n}/${analysis.total})` : "";
    bits.push(
      <Badge key="m" tone={VERDICT_TONE[v]} data-analysis={v} title={`${TIPS[v]} ${heuristicNote()}`}>
        <VerdictIcon verdict={v} />
        {VERDICT_BADGE[v]}
        {partial}
      </Badge>,
    );
  }
  if (busy > 0)
    bits.push(
      <Badge key="b" tone="info" data-analysis="busy" title={t("common.spectralAnalysisIn")}>
        <Loader2 size={12} aria-hidden className="animate-spin" />
        {t("common.analysisLower")}
      </Badge>,
    );
  return <>{bits}</>;
}

/** Grid cell: verdict icon + label + cutoff. */
export function AnalysisCell({ analysis }: { analysis: TrackAnalysis }) {
  const t = useT();
  if (analysis.status !== "done" || !analysis.data) {
    return (
      <span className="flex items-center gap-1.5 truncate text-xs text-zinc-500 dark:text-zinc-400" title={t.msg(analysis.message) || ANALYSIS_STATUS_LABEL[analysis.status]} data-analysis={analysis.status}>
        {analysis.status === "running" && <Loader2 size={14} aria-hidden className="shrink-0 animate-spin" />}
        {analysis.status === "error" && <CircleAlert size={14} aria-hidden className="shrink-0 text-red-700 dark:text-red-400" />}
        <span className="truncate">{ANALYSIS_STATUS_LABEL[analysis.status]}</span>
      </span>
    );
  }
  const d = analysis.data;
  const title = `${VERDICT_LABEL[d.verdict]} (${t("workspace.confidenceLevel", { level: CONFIDENCE_LABEL[d.confidence] ?? "" })})\n${d.explanation}`;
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

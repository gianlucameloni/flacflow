import { CircleAlert, Loader2, TriangleAlert } from "lucide-react";
import type { TrackAnalysis, TrackLevels } from "../api/types";
import {
  ANALYSIS_STATUS_LABEL,
  CONFIDENCE_LABEL,
  VERDICT_LABEL,
  formatKhz,
} from "../lib";
import { qualityFindings } from "./qualityMeasurements";
import { VerdictIcon } from "./StatusIcons";
import { fmtNumber, useT } from "../i18n";

const CLIP_WARN_RUNS = 10; // same threshold as the backend (core/dynamics.py)

/** True when the levels deserve an attention mark: true peak above 0 dBTP or clipping. */
export const levelsWarn = (lv: TrackLevels | undefined) =>
  !!lv && ((lv.true_peak_db != null && lv.true_peak_db > 0) || lv.clipped_runs > CLIP_WARN_RUNS);

/** Grid cell: verdict icon + label + cutoff + DR. */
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
  const lv = d.levels;
  const levelsLine = lv
    ? t("analysisLevels.line", {
        dr: lv.dr ?? "—",
        tp: lv.true_peak_db != null ? fmtNumber(lv.true_peak_db, 1) : "—",
        runs: lv.clipped_runs,
      })
    : t("analysisLevels.noData");
  const showDepth = d.verdict === "fake_24bit" ? d.cutoff_hz != null : d.findings?.includes("fake_24bit");
  const title = `${qualityFindings(d, t)} (${t("workspace.confidenceLevel", { level: CONFIDENCE_LABEL[d.confidence] ?? "" })})\n${t.msg(d.explanation)}\n${levelsLine}\n${t("analysisLevels.tip")}`;
  return (
    <span className="flex items-center gap-1.5 truncate text-xs" title={title} data-analysis={d.verdict}>
      <VerdictIcon verdict={d.verdict} />
      <span className="truncate">
        {d.cutoff_hz != null ? formatKhz(d.cutoff_hz) : VERDICT_LABEL[d.verdict]}
        {showDepth ? ` · ${t("signal.bits", { n: "≤16" })}` : ""}
        {" · "}
        {t("analysisLevels.dr", { n: lv?.dr ?? "—" })}
      </span>
      {levelsWarn(lv) && <TriangleAlert size={12} aria-label={t("analysisLevels.attention")} className="shrink-0 text-amber-700 dark:text-amber-400" />}
    </span>
  );
}

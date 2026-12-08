import { CircleAlert, Loader2, TriangleAlert } from "lucide-react";
import type { ReactElement } from "react";
import type { AlbumAnalysis, TrackAnalysis, TrackLevels, Verdict } from "../api/types";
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
import { fmtNumber, labelMap, useT } from "../i18n";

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
  const lv = analysis.levels;
  if (lv && lv.dr != null)
    bits.push(
      <Badge key="dr" data-analysis="dr" title={`${t("analysisLevels.albumDr", { n: lv.dr_tracks })} ${t("analysisLevels.tip")}`}>
        {t("analysisLevels.dr", { n: lv.dr })}
      </Badge>,
    );
  if (lv && lv.worst_tp_db != null) {
    const over = lv.worst_tp_db > 0;
    bits.push(
      <Badge key="tp" tone={over ? "warn" : "neutral"} data-analysis="tp" title={t("analysisLevels.worstTp", { tp: fmtNumber(lv.worst_tp_db, 1) })}>
        {over && <TriangleAlert size={12} aria-hidden />}
        {t("analysisLevels.tpShort", { tp: fmtNumber(lv.worst_tp_db, 1) })}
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
  const title = `${VERDICT_LABEL[d.verdict]} (${t("workspace.confidenceLevel", { level: CONFIDENCE_LABEL[d.confidence] ?? "" })})\n${d.explanation}\n${levelsLine}\n${t("analysisLevels.tip")}`;
  return (
    <span className="flex items-center gap-1.5 truncate text-xs" title={title} data-analysis={d.verdict}>
      <VerdictIcon verdict={d.verdict} />
      <span className="truncate">
        {d.cutoff_hz != null ? formatKhz(d.cutoff_hz) : VERDICT_LABEL[d.verdict]}
        {d.findings.includes("fake_24bit") && d.verdict !== "fake_24bit" ? " · 24b?" : ""}
        {d.verdict === "fake_24bit" ? " · 16 bit" : ""}
        {" · "}
        {t("analysisLevels.dr", { n: lv?.dr ?? "—" })}
      </span>
      {levelsWarn(lv) && <TriangleAlert size={12} aria-label={t("analysisLevels.attention")} className="shrink-0 text-amber-700 dark:text-amber-400" />}
    </span>
  );
}

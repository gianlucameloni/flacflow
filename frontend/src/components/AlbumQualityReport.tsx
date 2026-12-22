import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useRef } from "react";
import { api } from "../api/client";
import type { AlbumSummary, RipNotes, TrackView } from "../api/types";
import { lookup } from "../grid/tags";
import { fmtDateTime, fmtNumber, formatKhz, type TFn, useT } from "../i18n";
import { albumTitle, ANALYSIS_STATUS_LABEL, INTEGRITY_LABEL } from "../lib";
import { AccurateRipPanel } from "./AccurateRipPanel";
import { EditionComparisonPanel } from "./EditionComparisonPanel";
import { qualityResolution, qualityVerdictLabel } from "./qualityMeasurements";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

// i18n-ignore (offline report stylesheet)
const REPORT_STYLE = `
  body { margin: 2rem auto; max-width: 90rem; padding: 0 1rem; color: #18181b; font: 1rem/1.5 system-ui, sans-serif; }
  h2, p, li, th, td { overflow-wrap: anywhere; }
  table { width: 100%; min-width: 42rem; table-layout: fixed; border-collapse: collapse; font-size: .875rem; }
  caption { text-align: left; font-weight: bold; margin-bottom: .5rem; }
  th, td { padding: .5rem; text-align: left; vertical-align: top; border-bottom: 1px solid #d4d4d8; }
  thead th { background: #f4f4f5; }
  small { display: block; font-size: .85em; font-weight: normal; }
  [role="region"] { overflow-x: auto; }
  @media print { body { margin: 0; padding: 0; } table { min-width: 0; } tr { break-inside: avoid; } [role="region"] { overflow: visible; } }
`;

function reportFilename(album: AlbumSummary): string {
  const clean = albumTitle(album).normalize("NFC").replace(/[<>:"/\\|?*\p{C}]+/gu, "-").replace(/\s+/gu, " ").replace(/^[. -]+/, "");
  // Count code points so the name fits typical filesystem byte limits even with multibyte characters.
  const name = Array.from(clean).slice(0, 48).join("").replace(/^[. -]+|[. -]+$/g, "");
  return `flacflow-quality-${name || album.id}.html`;
}

function downloadReport(report: HTMLElement, filename: string, t: TFn) {
  const title = t("qualityReport.title");
  const doc = document.implementation.createHTMLDocument(title);
  doc.documentElement.lang = t.lang;
  const charset = doc.createElement("meta");
  charset.setAttribute("charset", "utf-8");
  doc.head.prepend(charset);
  const viewport = doc.createElement("meta");
  viewport.name = "viewport";
  viewport.content = "width=device-width, initial-scale=1"; // i18n-ignore (HTML viewport)
  const style = doc.createElement("style");
  style.textContent = REPORT_STYLE;
  doc.head.append(viewport, style);
  const heading = doc.createElement("h1");
  heading.textContent = title;
  const date = doc.createElement("p");
  date.textContent = t("qualityReport.savedOn", { date: fmtDateTime(new Date().toISOString()) });
  const content = doc.importNode(report, true);
  const albumName = content.querySelector("h3");
  if (albumName) {
    const subheading = doc.createElement("h2");
    subheading.textContent = albumName.textContent;
    albumName.replaceWith(subheading);
  }
  doc.body.append(heading, date, content);

  // i18n-ignore (HTML doctype)
  const url = URL.createObjectURL(new Blob(["<!doctype html>\n", doc.documentElement.outerHTML], { type: "text/html;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const cell = "px-3 py-2 align-top";
const detail = "block break-all text-xs font-normal text-zinc-600 dark:text-zinc-400";

function RipDeclarations({ notes }: { notes: RipNotes }) {
  const t = useT();
  if (!notes.partial && !notes.logs.length && !notes.cues.length) return null;
  return (
    <section aria-labelledby="rip-notes-heading" className="space-y-2 wrap-anywhere rounded-md border border-zinc-200 p-3 text-sm dark:border-zinc-700">
      <h3 id="rip-notes-heading" className="font-semibold">{t("ripNotes.title")}</h3>
      <p>{t("ripNotes.limits")}</p>
      <ul className="list-disc space-y-1 pl-5">
        {notes.logs.map((log) => {
          const claims = [
            log.errors && t("ripNotes.errors"),
            log.no_errors && t("ripNotes.clean"),
            log.accurate && t("ripNotes.accurate"),
            log.unverified && t("ripNotes.unverified"),
          ].filter(Boolean);
          return (
            <li key={log.file}>
              <bdi>{log.file}</bdi> ({log.tool}) · {claims.join(" · ") || t("ripNotes.unknown")}
            </li>
          );
        })}
        {notes.cues.map((cue) => (
          <li key={cue.file}>
            <bdi>{cue.file}</bdi> · {t("ripNotes.pre", { tracks: cue.pre.join(", ") })}
          </li>
        ))}
      </ul>
      {notes.cues.length > 0 && <p>{t("ripNotes.preHelp")}</p>}
      {notes.partial && <p>{t("ripNotes.partial")}</p>}
    </section>
  );
}

export function AlbumQualityReport({ album, tracks, showAccurateRip, open, onClose }: { showAccurateRip: boolean; album: AlbumSummary; tracks: TrackView[]; open: boolean; onClose: () => void }) {
  const t = useT();
  const report = useRef<HTMLDivElement>(null);
  const notes = useQuery({
    queryKey: ["rip-notes", album.id],
    queryFn: ({ signal }) => api.ripNotes(album.id, signal),
    enabled: open,
    retry: false,
    staleTime: 0,
    refetchOnWindowFocus: false,
  });
  const checked = tracks.filter(({ integrity }) => ["ok", "corrupt", "unverifiable"].includes(integrity.status)).length;
  const eligible = tracks.filter((track) => !track.lossy).length;
  const analysed = tracks.filter(({ analysis }) => analysis.status === "done" && analysis.data).length;
  const rateFormat = new Intl.NumberFormat(t.lang, { maximumFractionDigits: 3 });
  const notMeasured = t("qualityReport.notMeasured");
  const notApplicable = t("qualityReport.notApplicable");
  const columns = ["common.track", "workspace.integrity", "qualityReport.resolution", "common.analysis", "qualityReport.dr", "qualityReport.truePeak", "qualityReport.clipping"] as const;

  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onClose}
      size="full"
      title={t("qualityReport.title")}
      testId="album-quality-report"
      footer={
        <>
          <Button onClick={onClose}>{t("common.close")}</Button>
          <Button variant="primary" icon={Download} disabled={notes.isFetching} onClick={() => report.current && downloadReport(report.current, reportFilename(album), t)}>
            {t("qualityReport.download")}
          </Button>
        </>
      }
    >
      {open && <EditionComparisonPanel key={album.id} album={album} tracks={tracks} />}
      {open && (
        <div ref={report} className="space-y-3">
          <div>
            <h3 className="wrap-anywhere font-semibold">{albumTitle(album)}</h3>
            {album.artist && <p className="wrap-anywhere text-sm">{album.artist}</p>}
          </div>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            {t("qualityReport.integrityCoverage", { checked, total: tracks.length })}{" "}
            {eligible > 0 ? t("qualityReport.analysisCoverage", { analysed, eligible }) : t("analysisStatus.na")}
            {tracks.some((track) => !track.lossy && track.analysis.status === "pending") && (
              <span className="block">{t("qualityReport.howToMeasure", { menu: [t("workspace.more"), t("advanced.check")].join(" › "), action: t("common.startAnalysis") })}</span>
            )}
          </p>
          {notes.isFetching ? <p role="status">{t("common.loading")}</p>
            : notes.isError ? <p>{t("ripNotes.failed")}</p>
            : notes.data && <RipDeclarations notes={notes.data} />}
          <div role="region" aria-label={t("qualityReport.measurements")} tabIndex={0} className="overflow-x-auto rounded-md border border-zinc-200 focus-visible:outline-2 focus-visible:outline-indigo-500 dark:border-zinc-700">
            <table className="w-full min-w-[42rem] text-left text-sm">
              <caption className="sr-only">{t("qualityReport.measurements")}</caption>
              <thead className="bg-zinc-50 dark:bg-zinc-800">
                <tr>{columns.map((key) => <th className={cell} key={key} scope="col">{t(key)}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-zinc-200 dark:divide-zinc-700">
                {tracks.map((track) => {
                  const displayTitle = lookup(track.tags, "TITLE")?.[0]?.trim() || track.filename;
                  const analysis = track.analysis.status === "done" ? track.analysis.data : null;
                  const levels = analysis?.levels;
                  const missing = track.lossy ? notApplicable : notMeasured;
                  return (
                    <tr key={track.id}>
                      <th scope="row" className={`${cell} min-w-40 wrap-anywhere font-medium`}>
                        {displayTitle}
                        {displayTitle !== track.filename && <small className={detail}>{track.filename}</small>}
                        {album.disc_count > 1 && track.disc !== null && <small className={detail}>{t("qualityReport.disc", { n: track.disc })}</small>}
                      </th>
                      <td className={cell}>
                        {track.integrity.stale ? t("qualityReport.reloadSource") : INTEGRITY_LABEL[track.integrity.status]}
                        {track.integrity.message && <small className="block break-words">{t.msg(track.integrity.message)}</small>}
                      </td>
                      <td className={cell}>{qualityResolution(track, rateFormat, notMeasured)}</td>
                      <td className={`${cell} min-w-40`}>
                        {analysis ? (
                          <>
                            {[...new Set([analysis.verdict, ...(analysis.findings ?? [])])].map((verdict) => qualityVerdictLabel(verdict, t)).join(" · ")}
                            <small className="block text-xs text-zinc-600 dark:text-zinc-400">
                              {t("workspace.confidenceLevel", { level: t.dyn("confidence", analysis.confidence) })}
                              {analysis.cutoff_hz !== null && ` · ${t("common.cutoffValue", { value: formatKhz(analysis.cutoff_hz) })}`}
                            </small>
                          </>
                        ) : track.analysis.status === "done" ? notMeasured : ANALYSIS_STATUS_LABEL[track.analysis.status]}
                      </td>
                      <td className={cell}>{levels?.dr == null ? missing : fmtNumber(levels.dr)}</td>
                      <td className={cell}>{levels?.true_peak_db == null ? missing : t("analysisLevels.tpShort", { tp: fmtNumber(levels.true_peak_db, 1) })}</td>
                      <td className={cell}>{levels?.clipped_runs == null ? missing : fmtNumber(levels.clipped_runs)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">{t("qualityReport.limits")}</p>
        </div>
      )}
      {open && showAccurateRip && <AccurateRipPanel key={album.id} albumId={album.id} />}
    </Dialog>
  );
}

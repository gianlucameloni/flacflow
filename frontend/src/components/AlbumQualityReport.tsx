import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useId, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { QualityChart } from "./QualityChart";
import type { Metric } from "./qualityChartModel";
import { Tabs, TabPanel } from "./ui/Tabs";
import { api } from "../api/client";
import type { AlbumSummary, RipNotes, TrackView } from "../api/types";
import { lookup } from "../grid/tags";
import { fmtDateTime, fmtNumber, formatKhz, type TFn, useT } from "../i18n";
import { albumTitle, ANALYSIS_STATUS_LABEL, INTEGRITY_LABEL } from "../lib";
import { AccurateRipPanel } from "./AccurateRipPanel";
import { EditionComparisonPanel } from "./EditionComparisonPanel";
import {
  albumMeasurements,
  checkStates,
  reviewReasons,
  type QualityGroup,
  qualityFindings,
  qualityResolution,
} from "./qualityMeasurements";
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
  const clean = albumTitle(album)
    .normalize("NFC")
    .replace(/[<>:"/\\|?*\p{C}]+/gu, "-")
    .replace(/\s+/gu, " ")
    .replace(/^[. -]+/, "");
  // Count code points so the name fits typical filesystem byte limits even with multibyte characters.
  const name = Array.from(clean)
    .slice(0, 48)
    .join("")
    .replace(/^[. -]+|[. -]+$/g, "");
  return `flacflow-quality-${name || album.id}.html`;
}

function downloadReport(report: HTMLElement, album: AlbumSummary, tracks: TrackView[], t: TFn) {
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
  // Build the complete table on demand, even if the visible tab is filtered or unmounted.
  const table = doc.createElement("div");
  const root = createRoot(table);
  try {
    flushSync(() => root.render(<MeasurementsTable {...{ album, tracks, t }} />));
    doc.body.append(table.cloneNode(true));
  } finally {
    root.unmount();
  }
  const limits = doc.createElement("p");
  limits.textContent = t("qualityReport.limits");
  doc.body.append(limits);

  const url = URL.createObjectURL(
    // i18n-ignore (HTML doctype)
    new Blob(["<!doctype html>\n", doc.documentElement.outerHTML], { type: "text/html;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = reportFilename(album);
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const cell = "px-3 py-2 align-top";
const detail = "block break-all text-xs font-normal text-zinc-600 dark:text-zinc-400";

function RipDeclarations({ notes }: { notes: RipNotes }) {
  const t = useT();
  if (!notes.partial && !notes.logs.length && !notes.cues.length) return null;
  return (
    <section
      aria-labelledby="rip-notes-heading"
      className="space-y-2 wrap-anywhere rounded-control border border-zinc-200 p-3 text-sm dark:border-zinc-700"
    >
      <h3 id="rip-notes-heading" className="font-semibold">
        {t("ripNotes.title")}
      </h3>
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

export function AlbumQualityReport({
  album,
  tracks,
  showAccurateRip,
  open,
  onClose,
}: {
  showAccurateRip: boolean;
  album: AlbumSummary;
  tracks: TrackView[];
  open: boolean;
  onClose: () => void;
}) {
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
  const model = useMemo(() => albumMeasurements(open ? tracks : []), [open, tracks]);
  const { checked, eligible, analysed, ordered } = model;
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
          <span className="mr-auto text-xs">{t("qualityReport.full")}</span>
          <Button onClick={onClose}>{t("common.close")}</Button>
          <Button
            variant="primary"
            icon={Download}
            disabled={notes.isFetching}
            onClick={() => report.current && downloadReport(report.current, album, ordered, t)}
          >
            {t("qualityReport.download")}
          </Button>
        </>
      }
    >
      {open && <EditionComparisonPanel key={album.id} album={album} tracks={tracks} />}
      {open && (
        <>
          <div ref={report} className="space-y-3">
            <div>
              <h3 className="wrap-anywhere font-semibold">{albumTitle(album)}</h3>
              {album.artist && <p className="wrap-anywhere text-sm">{album.artist}</p>}
            </div>
            <p className="text-sm text-zinc-600 dark:text-zinc-400">
              {t("qualityReport.integrityCoverage", { checked, total: tracks.length })}{" "}
              {eligible > 0 ? t("qualityReport.analysisCoverage", { analysed, eligible }) : t("analysisStatus.na")}
              {tracks.some((track) => !track.lossy && track.analysis.status === "pending") && (
                <span className="block">
                  {t("qualityReport.howToMeasure", {
                    menu: [t("workspace.more"), t("advanced.check")].join(" › "),
                    action: t("common.startAnalysis"),
                  })}
                </span>
              )}
            </p>
            {notes.isFetching ? (
              <p role="status">{t("common.loading")}</p>
            ) : notes.isError ? (
              <p>{t("ripNotes.failed")}</p>
            ) : (
              notes.data && <RipDeclarations notes={notes.data} />
            )}
          </div>
          <QualityViews key={album.id} album={album} model={model} />
          <p className="text-sm text-zinc-600 dark:text-zinc-400">{t("qualityReport.limits")}</p>
        </>
      )}
      {open && showAccurateRip && <AccurateRipPanel key={album.id} albumId={album.id} />}
    </Dialog>
  );
}

function MeasurementsTable({ album, tracks, t }: { album: AlbumSummary; tracks: TrackView[]; t: TFn }) {
  const rateFormat = new Intl.NumberFormat(t.lang, { maximumFractionDigits: 3 });
  const notMeasured = t("qualityReport.notMeasured");
  const notApplicable = t("qualityReport.notApplicable");
  const columns = [
    "common.track",
    "workspace.integrity",
    "qualityReport.resolution",
    "common.analysis",
    "qualityReport.dr",
    "qualityReport.truePeak",
    "qualityReport.clipping",
  ] as const;
  return (
    <div
      role="region"
      aria-label={t("qualityReport.measurements")}
      tabIndex={0}
      className="overflow-x-auto rounded-control border border-zinc-200 focus-visible:outline-2 focus-visible:outline-indigo-500 dark:border-zinc-700"
    >
      <table className="w-full min-w-[42rem] text-left text-sm">
        <caption className="sr-only">{t("qualityReport.measurements")}</caption>
        <thead className="bg-zinc-50 dark:bg-zinc-800">
          <tr>
            {columns.map((key) => (
              <th className={cell} key={key} scope="col">
                {t(key)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-200 dark:divide-zinc-700">
          {tracks.map((track) => {
            const number = lookup(track.tags, "TRACKNUMBER")?.[0]?.trim();
            const displayTitle = lookup(track.tags, "TITLE")?.[0]?.trim() || track.filename;
            const analysis = track.analysis.status === "done" ? track.analysis.data : null;
            const levels = analysis?.levels;
            const missing = track.lossy ? notApplicable : notMeasured;
            return (
              <tr key={track.id}>
                <th scope="row" tabIndex={-1} data-quality-row={track.id} className={`${cell} min-w-40 wrap-anywhere font-medium`}>
                  {number && <span className="mr-2 tabular-nums">{number}</span>}
                  {displayTitle}
                  {displayTitle !== track.filename && <small className={detail}>{track.filename}</small>}
                  {album.disc_count > 1 && (
                    <small className={detail}>
                      {track.disc === null
                        ? t("qualityReport.unknownDisc")
                        : t("qualityReport.disc", { n: track.disc })}
                    </small>
                  )}
                </th>
                <td className={cell}>
                  {track.integrity.stale ? t("qualityReport.reloadSource") : INTEGRITY_LABEL[track.integrity.status]}
                  {track.integrity.message && (
                    <small className="block break-words">{t.msg(track.integrity.message)}</small>
                  )}
                </td>
                <td className={cell}>{qualityResolution(track, rateFormat, notMeasured)}</td>
                <td className={`${cell} min-w-40`}>
                  {analysis ? (
                    <>
                      {track.integrity.stale && <small className={detail}>{t("qualityReport.previous")}</small>}
                      {qualityFindings(analysis, t)}
                      <small className="block text-xs text-zinc-600 dark:text-zinc-400">
                        {t("workspace.confidenceLevel", { level: t.dyn("confidence", analysis.confidence) })}
                        {analysis.cutoff_hz !== null &&
                          ` · ${t("common.cutoffValue", { value: formatKhz(analysis.cutoff_hz) })}`}
                      </small>
                    </>
                  ) : track.analysis.status === "done" ? (
                    notMeasured
                  ) : (
                    ANALYSIS_STATUS_LABEL[track.analysis.status]
                  )}
                  {track.analysis.status === "error" && track.analysis.message && (
                    <small className={detail}>{t.msg(track.analysis.message)}</small>
                  )}
                </td>
                <td className={cell}>{levels?.dr == null ? missing : fmtNumber(levels.dr)}</td>
                <td className={cell}>
                  {levels?.true_peak_db == null
                    ? missing
                    : t("analysisLevels.tpShort", { tp: fmtNumber(levels.true_peak_db, 1) })}
                </td>
                <td className={cell}>{levels?.clipped_runs == null ? missing : fmtNumber(levels.clipped_runs)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

type QualityModel = ReturnType<typeof albumMeasurements>;
type View = "summary" | "charts" | "details";

function QualityViews({ album, model }: { album: AlbumSummary; model: QualityModel }) {
  const t = useT();
  const id = useId();
  const [view, setView] = useState<View>("summary");
  const [filter, setFilter] = useState<QualityGroup | null>(null);
  const [metric, setMetric] = useState<Metric | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const container = useRef<HTMLDivElement>(null);
  function navigate(target: "charts" | "details", trackId: number) {
    setView(target);
    setFilter(null);
    setSelected(trackId);
    requestAnimationFrame(() => {
      const field = target === "charts" ? "chart" : "row";
      const item = container.current?.querySelector<HTMLElement>(`[data-quality-${field}="${trackId}"]`);
      item?.focus({ preventScroll: true });
      item?.scrollIntoView({ block: "center", inline: "nearest" });
    });
  }
  const title = useRef<HTMLHeadingElement>(null);
  const tracks = filter ? (model.groups.get(filter) ?? []) : model.ordered;
  const label = (group: QualityGroup) =>
    t("qualityReport.group", {
      label: t(`qualityReport.${group}`),
      n: model.groups.get(group)?.length ?? 0,
    });
  const button = (group: QualityGroup) =>
    model.groups.has(group) && (
      <button
        type="button"
        className="link text-left"
        key={group}
        onClick={() => {
          setSelected(null);
          setFilter(group);
          setView("details");
          requestAnimationFrame(() => title.current?.focus());
        }}
      >
        {label(group)}
      </button>
    );
  return (
    <div ref={container} className="space-y-3">
      <Tabs<View>
        idPrefix={id}
        label={t("qualityReport.title")}
        className="flex-wrap"
        value={view}
        onChange={setView}
        items={[
          { value: "summary", label: t("qualityReport.summary") },
          { value: "charts", label: t("qualityReport.charts") },
          { value: "details", label: t("qualityReport.details") },
        ]}
      />
      <TabPanel idPrefix={id} value="summary" active={view === "summary"} className="grid gap-3 text-sm sm:grid-cols-2">
        <section className="card flex flex-col items-start gap-2 p-3">
          <h4 className="font-semibold">{model.groups.has("review") ? button("review") : t("qualityReport.review")}</h4>
          {!model.groups.has("review") && (
            <p>{t(model.checked || model.analysed ? "qualityReport.zero" : "qualityReport.noResults")}</p>
          )}
          {reviewReasons.map(button)}
        </section>
        <section className="card flex flex-col items-start gap-2 p-3">
          <h4 className="font-semibold">{t("qualityReport.incomplete")}</h4>
          {checkStates.map(button)}
        </section>
      </TabPanel>
      <TabPanel idPrefix={id} value="charts" active={view === "charts"}>
        <QualityChart
          tracks={model.ordered}
          multiDisc={album.disc_count > 1 || model.ordered.some(track => track.disc !== model.ordered[0]?.disc)}
          metric={metric}
          choose={setMetric}
          inspect={trackId => navigate("details", trackId)}
        />
      </TabPanel>
      <TabPanel idPrefix={id} value="details" active={view === "details"} className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <h4 ref={title} tabIndex={-1} className="font-semibold">
            {filter ? label(filter) : t("qualityReport.all")}
          </h4>
          {selected !== null && (
            <Button size="sm" onClick={() => navigate("charts", selected)}>
              {t("qualityReport.back")}
            </Button>
          )}
          {filter && (
            <Button size="sm" onClick={() => setFilter(null)}>
              {t("qualityReport.all")}
            </Button>
          )}
        </div>
        {tracks.length ? <MeasurementsTable {...{ album, tracks, t }} /> : <p>{t("qualityReport.empty")}</p>}
      </TabPanel>
    </div>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { AlbumTracks, TrackView } from "../api/types";
import { lookup } from "../grid/tags";
import { fmtNumber, formatKhz, type MessageKey, useT } from "../i18n";
import { albumTitle } from "../lib";
import { qualityResolution, qualityVerdictLabel } from "./qualityMeasurements";
import { Alert } from "./ui/Alert";
import { Field } from "./ui/Field";

interface EditionTrack {
  track: TrackView;
  name: string;
  title: string;
  slot: string;
}

type Relation = "titleAndPosition" | "titleOnly" | "positionOnly";
interface Pair {
  left?: EditionTrack;
  right?: EditionTrack;
  relation?: Relation;
}

function editionTracks({ album, tracks }: AlbumTracks): EditionTrack[] {
  return tracks.map((track) => {
    const title = lookup(track.tags, "TITLE")?.[0]?.trim() ?? "";
    const number = /^\d+(?=\s*(?:\/|$))/.exec(lookup(track.tags, "TRACKNUMBER")?.[0]?.trim() ?? "");
    const disc = track.disc ?? (album.disc_count === 1 ? 1 : null);
    return {
      track,
      name: title || track.filename,
      title: title.normalize("NFC").toLowerCase().replace(/\s+/gu, " "),
      slot: number && Number(number[0]) > 0 && disc !== null ? `${disc}.${Number(number[0])}` : "",
    };
  });
}

function group(tracks: EditionTrack[], key: (track: EditionTrack) => string) {
  const groups = new Map<string, EditionTrack[]>();
  for (const track of tracks) {
    const value = key(track);
    if (!value) continue;
    const matches = groups.get(value) ?? [];
    matches.push(track);
    groups.set(value, matches);
  }
  return groups;
}

function pairEditions(left: EditionTrack[], right: EditionTrack[]): Pair[] {
  const matched = new Map<number, Pair>();
  const used = new Set<number>();
  const rules: [Relation, (track: EditionTrack) => string][] = [
    ["titleAndPosition", (t) => t.title && t.slot && `${t.slot}:${t.title}`],
    ["titleOnly", (t) => t.title],
    ["positionOnly", (t) => t.slot],
  ];
  for (const [relation, rule] of rules) {
    const a = group(left.filter(({ track }) => !matched.has(track.id)), rule);
    const b = group(right.filter(({ track }) => !used.has(track.id)), rule);
    for (const [value, l] of a) {
      const r = b.get(value);
      if (l.length !== 1 || r?.length !== 1) continue;
      matched.set(l[0]!.track.id, { left: l[0], right: r[0], relation });
      used.add(r[0]!.track.id);
    }
  }
  return [...left.map((track) => matched.get(track.track.id) ?? { left: track }), ...right.filter(({ track }) => !used.has(track.id)).map((track) => ({ right: track }))];
}

function Measurements({ track, rateFormat }: { track: TrackView; rateFormat: Intl.NumberFormat }) {
  const t = useT();
  const d = track.analysis.status === "done" ? track.analysis.data : null;
  const levels = d?.levels;
  const missing = t(track.lossy ? "qualityReport.notApplicable" : "qualityReport.notMeasured");
  return (
    <div className="space-y-0.5">
      <p>{qualityResolution(track, rateFormat, missing)}</p>
      <p>{d ? qualityVerdictLabel(d.verdict, t) : track.analysis.status === "done" ? missing : t.dyn("analysisStatus", track.analysis.status)}</p>
      {d?.cutoff_hz != null && <p>{t("common.cutoffValue", { value: formatKhz(d.cutoff_hz) })}</p>}
      <p>{t("analysisLevels.dr", { n: levels?.dr ?? missing })}</p>
      <p>{t("editionCompare.trackPeak", { value: levels?.peak_db == null ? missing : t("editionCompare.dbfs", { n: fmtNumber(levels.peak_db, 1) }) })}</p>
      <p>{t("editionCompare.trackTruePeak", { value: levels?.true_peak_db == null ? missing : t("analysisLevels.tpShort", { tp: fmtNumber(levels.true_peak_db, 1) }) })}</p>
    </div>
  );
}

const relationLabels: Record<Relation, MessageKey> = {
  titleAndPosition: "editionCompare.titleAndPosition",
  titleOnly: "editionCompare.titleOnly",
  positionOnly: "editionCompare.positionOnly",
};

const headerCell = "px-3 py-2 align-top font-medium";
const cell = "px-3 py-2 align-top";

function EditionResults({ left, right }: { left: AlbumTracks; right: AlbumTracks }) {
  const t = useT();
  const pairs = pairEditions(editionTracks(left), editionTracks(right));
  const rateFormat = new Intl.NumberFormat(t.lang, { maximumFractionDigits: 3 });
  const editions = [left, right];
  const snapshot = ({ album, tracks }: AlbumTracks) => {
    const levels = album.analysis.levels;
    return t("editionCompare.albumMeasures", {
      dr: levels.dr ?? t("qualityReport.notMeasured"),
      peak: levels.worst_tp_db == null ? t("qualityReport.notMeasured") : t("analysisLevels.tpShort", { tp: fmtNumber(levels.worst_tp_db, 1) }),
      drCount: levels.dr_tracks,
      peakCount: tracks.filter((track) => track.analysis.status === "done" && track.analysis.data?.levels?.true_peak_db != null).length,
      total: tracks.length,
    });
  };
  return (
    <div className="space-y-3" data-testid="edition-results">
      <dl className="grid gap-3 sm:grid-cols-2">
        {editions.map((edition) => (
          <div className="min-w-0 wrap-anywhere rounded-md border border-zinc-200 p-3 dark:border-zinc-700" key={edition.album.id}>
            <dt className="font-medium">{albumTitle(edition.album)}</dt>
            <dd className="font-mono text-xs text-zinc-600 dark:text-zinc-400">{edition.album.folder_rel || edition.album.folder_name}</dd>
            <dd>{snapshot(edition)}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("editionCompare.pairingHelp")}</p>
      <div role="region" aria-label={t("editionCompare.trackTable")} tabIndex={0} className="overflow-x-auto rounded-md border border-zinc-200 focus-visible:outline-2 focus-visible:outline-indigo-500 dark:border-zinc-700">
        <table className="w-full min-w-[42rem] text-left text-sm">
          <caption className="sr-only">{t("editionCompare.trackTable")}</caption>
          <thead className="bg-zinc-50 dark:bg-zinc-800">
            <tr>
              <th scope="col" className={headerCell}>{t("editionCompare.pairing")}</th>
              {editions.map((edition) => <th scope="col" key={edition.album.id} className={`${headerCell} wrap-anywhere`}>{albumTitle(edition.album)}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-200 dark:divide-zinc-700">
            {pairs.map(({ left: l, right: r, relation }) => (
              <tr key={l?.track.id ?? r?.track.id}>
                <th scope="row" className={headerCell}>{relation ? t(relationLabels[relation]) : t("editionCompare.unpaired")}</th>
                {[l, r].map((item, index) => (
                  <td key={index} className={`${cell} w-2/5 wrap-anywhere`}>
                    {item ? (
                      <>
                        <p className="font-medium">{item.name}</p>
                        {item.slot && <p className="mb-1 text-xs text-zinc-600 dark:text-zinc-400">{t("editionCompare.slot", { slot: item.slot.replace(".", "/") })}</p>}
                        <Measurements track={item.track} rateFormat={rateFormat} />
                      </>
                    ) : t("editionCompare.noTrack")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function EditionComparisonPanel({ album, tracks }: AlbumTracks) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [other, setOther] = useState<number | null>(null);
  const all = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: open });
  const others = all.data?.filter((item) => item.id !== album.id && item.track_count > 0) ?? [];
  const selected = others.find((a) => a.id === other)?.id;
  const edition = useQuery({ queryKey: ["album-tracks", selected], queryFn: () => api.albumTracks(selected!), enabled: open && selected !== undefined });
  return (
    <details className="space-y-3 border-b border-zinc-200 pb-3 text-sm dark:border-zinc-700" onToggle={(e) => setOpen(e.currentTarget.open)} data-testid="edition-comparison">
      <summary className="cursor-pointer font-semibold">{t("editionCompare.title")}</summary>
      {open && (
        <>
          {all.error && <Alert tone="error">{all.error.message}</Alert>}
          {all.isLoading && <p role="status">{t("common.loading")}</p>}
          {all.isSuccess && others.length === 0 && <p>{t("editionCompare.noAlbums")}</p>}
          {others.length > 0 && (
            <Field label={t("editionCompare.other")}>
              <select className="input" value={selected ?? ""} onChange={(e) => setOther(e.target.value ? Number(e.target.value) : null)}>
                <option value="">{t("editionCompare.select")}</option>
                {others.map((item) => <option value={item.id} key={item.id}>{albumTitle(item)} · {item.folder_rel}</option>)}
              </select>
            </Field>
          )}
          {edition.error && <Alert tone="error">{edition.error.message}</Alert>}
          {edition.isLoading && <p role="status">{t("common.loading")}</p>}
          {edition.data && <EditionResults left={{ album, tracks }} right={edition.data} />}
        </>
      )}
    </details>
  );
}

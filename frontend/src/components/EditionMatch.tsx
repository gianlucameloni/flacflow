import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { AlbumTracks, EditionEvidence, IntlRelease, TrackView } from "../api/types";
import { lookup } from "../grid/tags";
import { useT } from "../i18n";
import { albumTitle, formatDuration } from "../lib";
import { releaseFacts, releaseLabel, SOURCE_NAME } from "./intlShared";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

const FACTS = {
  BARCODE: "edition.factBarcode",
  LABEL: "edition.factLabel",
  PUBLISHER: "edition.factPublisher",
  CATALOGNUMBER: "edition.factCatalogNumber",
} as const;
const TABLE = "w-full table-fixed text-left text-sm";
const HEADER = "bg-zinc-50 dark:bg-zinc-800/50";
const CELL = "wrap-anywhere px-2 py-2 align-top sm:px-3";
const DIVIDER = "border-l border-zinc-200 dark:border-zinc-700";
const ROWS = "divide-y divide-zinc-200 border-t border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700";
const MUTED = "text-xs text-zinc-600 dark:text-zinc-400";
const DIFFERENT = "font-semibold text-amber-800 dark:text-amber-300";

type EvidenceTrack = EditionEvidence["tracks"][number];

function localTrack(track: TrackView): EvidenceTrack {
  return {
    disc: track.disc,
    number: parseInt(lookup(track.tags, "TRACKNUMBER")?.[0] ?? "", 10) || null,
    duration: track.duration || null,
    title: lookup(track.tags, "TITLE")?.[0] || track.filename,
  };
}

function comparable(value: string) {
  return value.trim().normalize("NFC").toLowerCase().replace(/\s+/gu, " ");
}

function TrackCell({ track, other, online }: { track: EvidenceTrack | undefined; other: EvidenceTrack | undefined; online?: boolean }) {
  const t = useT();
  const className = `${CELL}${online ? ` ${DIVIDER}` : ""}`;
  if (!track) return <td className={`${className} ${MUTED}`}>{t("edition.noTrack")}</td>;

  const position = [
    track.disc === null ? null : t("edition.disc", { n: track.disc }),
    track.number === null ? null : t("edition.track", { n: track.number }),
  ].filter(Boolean).join(" · ");
  const duration = track.duration === null ? null : formatDuration(track.duration);
  const positionDiffers = other && (
    (track.disc !== null && other.disc !== null && track.disc !== other.disc) ||
    (track.number !== null && other.number !== null && track.number !== other.number)
  );
  const durationDiffers = duration && other?.duration != null && duration !== formatDuration(other.duration);
  const titleDiffers = !!(track.title && other?.title && comparable(track.title) !== comparable(other.title));
  return (
    <td className={className}>
      <div className={`mb-0.5 flex flex-wrap items-baseline justify-between gap-x-2 tabular-nums ${MUTED}`}>
        <span className={positionDiffers ? DIFFERENT : ""}>{position}</span>
        {duration && <span className={durationDiffers ? DIFFERENT : ""}>{duration}</span>}
      </div>
      <div className={titleDiffers ? DIFFERENT : ""}>{track.title || "—"}</div>
    </td>
  );
}

export function EditionMatch({ albumId, candidates, matched, confirmed, workspace, workspaceError, onChoose, onClose }: {
  albumId: number;
  candidates: IntlRelease[];
  matched: IntlRelease | undefined;
  confirmed: boolean;
  workspace: AlbumTracks | undefined;
  workspaceError: string | undefined;
  onChoose: (id: string) => void;
  onClose: () => void;
}) {
  const t = useT();
  const heading = useRef<HTMLHeadingElement>(null);
  const [candidateId, setCandidateId] = useState(matched?.id ?? candidates[0]?.id ?? "");
  const candidate = candidates.find((r) => r.id === candidateId);
  const evidence = useQuery({
    queryKey: ["edition-evidence", albumId, candidateId],
    queryFn: () => api.editionEvidence(albumId, candidateId),
    enabled: !!candidate,
    retry: false,
    refetchOnWindowFocus: false,
  });
  useEffect(() => { heading.current?.focus(); }, []);

  const remote = evidence.data?.tracks ?? [];
  const local = workspace?.tracks.map(localTrack) ?? [];
  const facts: EditionEvidence["facts"] = {
    BARCODE: candidate?.barcode ?? undefined,
    LABEL: candidate?.label ?? undefined,
    CATALOGNUMBER: candidate?.catno ?? undefined,
    ...Object.fromEntries(Object.entries(evidence.data?.facts ?? {}).filter(([, value]) => !!value)),
  };
  const error = evidence.error?.message ?? (evidence.data?.error ? t.msg(evidence.data.error) : null);
  const waiting = evidence.isFetching || (!workspace && !workspaceError);

  return (
    <section className="space-y-4" data-testid="edition-match">
      <div>
        <h3 ref={heading} tabIndex={-1} className="font-semibold focus:outline-none">{t("edition.title")}</h3>
        <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("edition.previewHelp")}</p>
      </div>
      {candidates.length > 1 && (
        <label className="block min-w-0 max-w-3xl space-y-1 text-sm font-medium">
          <span>{t("edition.chooseCandidate")}</span>
          <select className="select truncate" value={candidateId} onChange={(e) => setCandidateId(e.target.value)} data-testid="edition-candidate">
            {candidates.map((r) => <option key={r.id} value={r.id}>{releaseLabel(r, true)}</option>)}
          </select>
        </label>
      )}
      {candidate && (
        <>
          <div className="overflow-hidden rounded-md border border-zinc-200 dark:border-zinc-700">
            <table className={TABLE} data-testid="edition-facts">
              <caption className="sr-only">{t("edition.details")}</caption>
              <colgroup><col className="w-1/4 sm:w-1/5" /><col /><col /></colgroup>
              <thead className={HEADER}>
                <tr>
                  <th scope="col" className={`${CELL} font-medium`}>{t("onlineFill.colField")}</th>
                  <th scope="col" className={`${CELL} ${DIVIDER} font-medium`}>
                    <p className={MUTED}>{t("edition.local")}</p>
                    {workspace && <><p>{albumTitle(workspace.album)}</p><p className={MUTED}>{workspace.album.artist}</p></>}
                  </th>
                  <th scope="col" className={`${CELL} ${DIVIDER} bg-indigo-50 font-medium dark:bg-indigo-950/30`} data-testid="edition-preview-release">
                    <p className={MUTED}>{t("edition.candidate")}</p>
                    <p>{candidate.title}</p>
                    <p className={MUTED}>{[candidate.artist, SOURCE_NAME[candidate.source], candidate.date, ...releaseFacts(candidate)].filter(Boolean).join(" · ")}</p>
                    {candidate.id === matched?.id && <Badge className="mt-1 whitespace-normal" tone={confirmed ? "info" : "neutral"}>{t(confirmed ? "edition.inUse" : "edition.suggested")}</Badge>}
                  </th>
                </tr>
              </thead>
              <tbody className={ROWS}>
                {(Object.keys(FACTS) as (keyof typeof FACTS)[]).map((tag) => {
                  const workspaceValues = [...new Set(workspace?.tracks.flatMap((track) => lookup(track.tags, tag) ?? []))].filter(Boolean).join(" / ");
                  const onlineValue = facts[tag];
                  const differs = !!(workspaceValues && onlineValue && comparable(workspaceValues) !== comparable(onlineValue));
                  return (
                    <tr key={tag}>
                      <th scope="row" className={`${CELL} ${MUTED} font-medium`}>
                        {t(FACTS[tag])}
                        {differs && <span className={`block ${DIFFERENT}`}>{t("edition.different")}</span>}
                      </th>
                      <td className={`${CELL} ${DIVIDER}`}>{workspaceValues || "—"}</td>
                      <td className={`${CELL} ${DIVIDER}${differs ? ` ${DIFFERENT}` : ""}`}>{onlineValue || "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {waiting && <p className="flex items-center gap-2 text-sm" role="status"><Spinner /> {t("common.loading")}</p>}
          {workspaceError && <Alert tone="warn">{workspaceError}</Alert>}
          {error && <Alert tone="warn">{error}</Alert>}
          {!evidence.isFetching && !error && remote.length === 0 && <p className={MUTED}>{t("edition.noTracklist")}</p>}
          {workspace && remote.length > 0 && (
            <div className="space-y-1">
              <p className={MUTED}>{t("edition.tracklistHelp")}</p>
              <div role="region" tabIndex={0} aria-label={t("edition.tracklist")} className="max-h-72 overflow-auto rounded-md border border-zinc-200 dark:border-zinc-700">
                <table className={TABLE} data-testid="edition-tracklist">
                  <thead className={`sticky top-0 ${HEADER} dark:bg-zinc-800`}>
                    <tr>
                      <th scope="col" className={`${CELL} font-medium`}>{t("edition.localTracks", { n: local.length })}</th>
                      <th scope="col" className={`${CELL} ${DIVIDER} font-medium`}>{t("edition.candidateTracks", { n: remote.length })}</th>
                    </tr>
                  </thead>
                  <tbody className={ROWS}>
                    {Array.from({ length: Math.max(local.length, remote.length) }, (_, index) => (
                      <tr key={index}><TrackCell track={local[index]} other={remote[index]} /><TrackCell track={remote[index]} other={local[index]} online /></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
      <div className="sticky -bottom-4 -mx-5 -mb-4 flex flex-wrap justify-end gap-2 border-t border-zinc-200 bg-white px-5 py-3 dark:border-zinc-700 dark:bg-zinc-900">
        <Button onClick={onClose} data-testid="edition-cancel">{t("common.cancel")}</Button>
        <Button variant="primary" disabled={!candidate || evidence.isFetching} onClick={() => candidate && onChoose(candidate.id)} data-testid="edition-confirm">
          {t("edition.confirm")}
        </Button>
      </div>
    </section>
  );
}

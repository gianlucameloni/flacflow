import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { EditionEvidence, IntlRelease, TrackRow } from "../api/types";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { releaseLabel } from "./intlShared";
import { RT } from "./reviewTable";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

const FACTS = ["BARCODE", "LABEL", "PUBLISHER", "CATALOGNUMBER"] as const;

type EvidenceTrack = EditionEvidence["tracks"][number];

function tagValues(track: TrackRow, tag: string) {
  const key = Object.keys(track.tags).find((key) => key.toUpperCase() === tag);
  return key ? track.tags[key] ?? [] : [];
}

function localTrack(track: TrackRow): EvidenceTrack {
  return {
    disc: parseInt(tagValues(track, "DISCNUMBER")[0] ?? "", 10) || null,
    number: parseInt(tagValues(track, "TRACKNUMBER")[0] ?? "", 10) || null,
    duration: track.duration || null,
    title: tagValues(track, "TITLE")[0] || track.rel_path,
  };
}

function TrackCell({ track }: { track: EvidenceTrack | undefined }) {
  if (!track) return <td className={RT.td}>—</td>;
  const position = [track.disc, track.number].filter((n) => n !== null).join(".");
  return (
    <td className={RT.td}>
      {position && <span className="mr-2 text-xs tabular-nums text-zinc-500">{position}</span>}
      {track.title}
      {track.duration !== null && <span className="ml-2 whitespace-nowrap text-xs tabular-nums text-zinc-500">{formatDuration(track.duration)}</span>}
    </td>
  );
}

export function EditionMatch({ albumId, candidates, tracks, onChoose, onClose }: {
  albumId: number;
  candidates: IntlRelease[];
  tracks: TrackRow[];
  onChoose: (id: string) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [candidateId, setCandidateId] = useState("");
  const candidate = candidates.find((r) => r.id === candidateId);
  const evidence = useQuery({
    queryKey: ["edition-evidence", albumId, candidateId],
    queryFn: () => api.editionEvidence(albumId, candidateId),
    enabled: !!candidate,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const remote = evidence.data?.tracks ?? [];
  const local = tracks.map(localTrack);
  const facts = {
    BARCODE: candidate?.barcode,
    LABEL: candidate?.label,
    CATALOGNUMBER: candidate?.catno,
    ...Object.fromEntries(Object.entries(evidence.data?.facts ?? {}).filter(([, value]) => !!value)),
  } as EditionEvidence["facts"];
  const error = evidence.error?.message ?? (evidence.data?.error ? t.msg(evidence.data.error) : null);

  return (
    <section className="space-y-3 rounded-md border border-zinc-200 p-3 dark:border-zinc-700" data-testid="edition-match">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium">{t("edition.title")}</h3>
        <select
          className="select min-w-0 flex-1 text-xs"
          value={candidateId}
          onChange={(e) => setCandidateId(e.target.value)}
          aria-label={t("edition.chooseCandidate")}
          data-testid="edition-candidate"
        >
          <option value="">{t("edition.chooseCandidate")}</option>
          {candidates.map((r) => <option key={r.id} value={r.id}>{releaseLabel(r, true)}</option>)}
        </select>
        <Button size="sm" onClick={onClose}>{t("common.cancel")}</Button>
      </div>
      {candidate && (
        <>
          <div className="overflow-x-auto">
            <table className={RT.table}>
              <thead className={RT.thead}>
                <tr>
                  <th scope="col" className={RT.th}>{t("onlineFill.colField")}</th>
                  <th scope="col" className={RT.th}>{t("edition.local")}</th>
                  <th scope="col" className={RT.th}>{t("edition.candidate")}</th>
                </tr>
              </thead>
              <tbody>
                {FACTS.map((tag) => (
                  <tr className={RT.row} key={tag}>
                    <th scope="row" className={RT.th}>{tag}</th>
                    <td className={RT.td}>{[...new Set(tracks.flatMap((track) => tagValues(track, tag)))].join(" / ") || "—"}</td>
                    <td className={RT.td}>{facts[tag] || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {evidence.isFetching && <p className="flex items-center gap-2 text-sm" role="status"><Spinner /> {t("common.loading")}</p>}
          {error && <Alert tone="warn">{error}</Alert>}
          {!evidence.isFetching && remote.length === 0 && <p className="text-sm text-zinc-500">{t("edition.noTracklist")}</p>}
          <div className="max-h-64 overflow-auto">
            <table className={RT.table} data-testid="edition-tracklist">
              <thead className={RT.thead}>
                <tr>
                  <th scope="col" className={RT.th}>{t("edition.localTracks", { n: local.length })}</th>
                  <th scope="col" className={RT.th}>{t("edition.candidateTracks", { n: candidate.tracks ?? remote.length })}</th>
                </tr>
              </thead>
              <tbody>
                {Array.from({ length: Math.max(local.length, remote.length) }, (_, index) => (
                  <tr key={index} className={RT.row}><TrackCell track={local[index]} /><TrackCell track={remote[index]} /></tr>
                ))}
              </tbody>
            </table>
          </div>
          <Button size="sm" variant="primary" disabled={evidence.isFetching} onClick={() => onChoose(candidate.id)} data-testid="edition-confirm">
            {t("edition.confirm")}
          </Button>
        </>
      )}
    </section>
  );
}

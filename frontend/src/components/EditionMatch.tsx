import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { editionRows } from "./editionRows";
import { api } from "../api/client";
import type { AlbumTracks, EditionEvidence, IntlRelease, TrackView } from "../api/types";
import { lookup } from "../grid/tags";
import { useT } from "../i18n";
import { albumTitle, formatDuration } from "../lib";
import { reasonText, releaseFacts, releaseFormats, releaseLabel, SOURCE_NAME } from "./intlShared";
import { ProviderIssues } from "./normalize/ReviewAlerts";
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
const RELEASE_DETAILS = {
  date: "edition.releaseDate",
  country: "edition.country",
  format: "edition.format",
  id: "edition.releaseId",
} as const;
const TABLE = "w-full table-fixed text-left text-sm";
const HEADER = "bg-zinc-50 dark:bg-zinc-800/50";
const CELL = "wrap-anywhere px-2 py-2 align-top sm:px-3";
const DIVIDER = "border-l border-zinc-200 dark:border-zinc-700";
const ROWS = "divide-y divide-zinc-200 border-t border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700";
const MUTED = "text-xs text-zinc-600 dark:text-zinc-400";
const DIFFERENT = "font-semibold text-amber-800 dark:text-amber-300";

type EvidenceTrack = EditionEvidence["tracks"][number];
export type EditionComparison = "workspace" | "online";

function localTrack(track: TrackView): EvidenceTrack & { id: number } {
  return {
    id: track.id,
    disc: track.disc,
    number: parseInt(lookup(track.tags, "TRACKNUMBER")?.[0] ?? "", 10) || null,
    duration: track.duration || null,
    title: lookup(track.tags, "TITLE")?.[0] || track.filename,
  };
}

function comparable(value: string) {
  return value.trim().normalize("NFC").toLowerCase().replace(/\s+/gu, " ");
}

function TrackCell({ track, other, right, unavailable, reason }: {
  reason?: string;
  track: EvidenceTrack | undefined;
  other: EvidenceTrack | undefined;
  right?: boolean;
  unavailable: boolean;
}) {
  const t = useT();
  const className = `${CELL}${right ? ` ${DIVIDER}` : ""}`;
  if (!track) return <td className={`${className} ${MUTED}`}>{unavailable ? "—" : t("edition.noTrack")}</td>;

  return (
    <td className={className}>
      <TrackContent track={track} other={other} />
      {reason && <div className={reason.endsWith("_conflict") ? DIFFERENT : MUTED}>{reasonText(reason)}</div>}
    </td>
  );
}

function TrackContent({ track, other }: { track: EvidenceTrack; other?: EvidenceTrack }) {
  const t = useT();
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
  const titleDiffers = !!(track.title && other?.title && track.title.normalize() !== other.title.normalize());
  return (
    <>
      <div className={`mb-0.5 flex flex-wrap items-baseline justify-between gap-x-2 tabular-nums ${MUTED}`}>
        <span className={positionDiffers ? DIFFERENT : ""}>{position}</span>
        {duration && <span className={durationDiffers ? DIFFERENT : ""}>{duration}</span>}
      </div>
      <div className={`whitespace-pre-wrap wrap-anywhere ${titleDiffers ? DIFFERENT : ""}`}>{track.title || "—"}</div>
    </>
  );
}

function TrackPreview({ tracks }: { tracks: EvidenceTrack[] }) {
  return (
    <ol className={`max-h-64 overflow-auto text-sm ${ROWS}`}>
      {tracks.map((track, i) => (
        <li className="py-2 pr-2" key={`${track.disc}-${track.number}-${i}`}>
          <TrackContent track={track} />
        </li>
      ))}
    </ol>
  );
}

export function LocalTrackPreview({ album }: { album: AlbumTracks }) {
  return <TrackPreview tracks={album.tracks.map(localTrack)} />;
}

export function RemoteTrackPreview({ albumId, release, includeRules }: {
  albumId: number;
  release: IntlRelease;
  includeRules?: boolean;
}) {
  const t = useT();
  const { tracks, loading, error, retry } = useEditionEvidence(albumId, release, includeRules);
  return (
    <>
      {loading && <p role="status"><Spinner /> {t("common.loading")}</p>}
      {error && <ProviderIssues partial busy={loading} retry={retry}
        issues={error instanceof Error ? [] : [{ source: release.source, error }]}
        errors={error instanceof Error ? [error] : []} />}
      {tracks.length > 0 ? <TrackPreview tracks={tracks} /> :
        !loading && !error && <p className={MUTED}>{t("edition.noTracklist")}</p>}
    </>
  );
}

function useEditionEvidence(albumId: number, candidate: IntlRelease | undefined, includeRules?: boolean) {
  const candidateId = candidate?.id ?? "";
  const evidence = useQuery({
    queryKey: ["edition-evidence", albumId, candidateId, candidate?.store, includeRules],
    queryFn: () => api.editionEvidence(albumId, candidateId, candidate?.store, includeRules),
    enabled: !!candidate,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const facts: EditionEvidence["facts"] = {
    BARCODE: candidate?.barcode ?? undefined,
    LABEL: candidate?.label ?? undefined,
    CATALOGNUMBER: candidate?.catno ?? undefined,
    ...Object.fromEntries(Object.entries(evidence.data?.facts ?? {}).filter(([, value]) => !!value)),
  };
  return {
    facts,
    tracks: evidence.data?.tracks ?? [],
    alignment: evidence.data?.alignment,
    loading: evidence.isFetching,
    error: evidence.error ?? evidence.data?.error,
    retry: () => void evidence.refetch(),
  };
}

function releaseDetails(release: IntlRelease) {
  return {
    date: release.date,
    country: release.store ?? release.country,
    format: releaseFormats(release),
    id: release.id.split(":")[1],
  };
}

function EditionPicker({ title, testId, candidates, value, other, onChange }: {
  title: string;
  testId: string;
  candidates: IntlRelease[];
  value: string;
  other?: string;
  onChange: (id: string) => void;
}) {
  const labels = candidates.map((release) => releaseLabel(release, true));
  return (
    <label className="block min-w-0 space-y-1 text-sm font-medium">
      <span>{title}</span>
      <select className="select truncate" value={value} onChange={(e) => {
        if (e.target.value !== other) onChange(e.target.value);
      }} data-testid={testId}>
        {candidates.map((release, i) => (
          <option key={release.id} value={release.id} disabled={release.id === other}>
            {labels.indexOf(labels[i]!) === labels.lastIndexOf(labels[i]!) ? labels[i] : `${labels[i]} · ${release.id.split(":")[1]}`}
          </option>
        ))}
      </select>
    </label>
  );
}

function ReleaseHeading({ release, title, matched, confirmed, includeDetails }: {
  release: IntlRelease;
  title: string;
  matched: IntlRelease | undefined;
  confirmed: boolean;
  includeDetails?: boolean;
}) {
  const t = useT();
  const details = includeDetails ? [release.date, ...releaseFacts(release)] : [];
  return (
    <>
      <p className={MUTED}>{title}</p>
      <p>{release.title}</p>
      <p className={MUTED}>{[release.artist, SOURCE_NAME[release.source], ...details].filter(Boolean).join(" · ")}</p>
      {release.id === matched?.id && <Badge className="mt-1 whitespace-normal" tone={confirmed ? "info" : "neutral"}>{t(confirmed ? "edition.inUse" : "edition.suggested")}</Badge>}
    </>
  );
}

function FactRow({ label, left, right, identifier }: {
  label: string;
  left: string | null | undefined;
  right: string | null | undefined;
  identifier?: boolean;
}) {
  const t = useT();
  const differs = !!(!identifier && left && right && comparable(left) !== comparable(right));
  return (
    <tr>
      <th scope="row" className={`${CELL} ${MUTED} font-medium`}>
        {label}
        {differs && <span className={`block ${DIFFERENT}`}>{t("edition.different")}</span>}
      </th>
      <td className={`${CELL} ${DIVIDER}${differs ? ` ${DIFFERENT}` : ""}`}>{left || "—"}</td>
      <td className={`${CELL} ${DIVIDER}${differs ? ` ${DIFFERENT}` : ""}`}>{right || "—"}</td>
    </tr>
  );
}

function TrackLists({ left, right, leftLabel, rightLabel, alignment }: {
  alignment?: EditionEvidence["alignment"];
  left: EvidenceTrack[];
  right: EvidenceTrack[];
  leftLabel: string;
  rightLabel: string;
}) {
  const t = useT();
  if (left.length === 0 && right.length === 0) return null;
  const rows = editionRows(left, right, alignment);
  const unmatched = rows.filter((row) => !row.left || !row.right).length;
  return (
    <div className="space-y-1">
      <p className={MUTED}>{t("edition.tracklistHelp")}{unmatched > 0 && ` · ${t("metadata.noAlignment")} (${unmatched})`}</p>
      <div role="region" tabIndex={0} aria-label={t("edition.tracklist")} className="max-h-72 overflow-auto rounded-control border border-zinc-200 dark:border-zinc-700">
        <table className={TABLE} data-testid="edition-tracklist">
          <thead className={`sticky top-0 ${HEADER} dark:bg-zinc-800`}>
            <tr>
              <th scope="col" className={`${CELL} font-medium`}>{leftLabel}</th>
              <th scope="col" className={`${CELL} ${DIVIDER} font-medium`}>{rightLabel}</th>
            </tr>
          </thead>
          <tbody className={ROWS}>
            {rows.map(({ left: a, right: b, verified, reason }, index) => (
              <tr key={index} data-verified={verified}>
                <TrackCell track={a} other={b} reason={reason} unavailable={left.length === 0} />
                <TrackCell track={b} other={a} unavailable={right.length === 0} right />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function EditionMatch({ albumId, includeRules, comparison, candidates, matched, confirmed, workspace, workspaceError, onChoose, onClose }: {
  albumId: number;
  includeRules?: boolean;
  comparison: EditionComparison;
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
  const onlinePair = comparison === "online";
  const defaultId = matched?.id ?? candidates[0]?.id ?? "";
  const [leftId, setLeftId] = useState(defaultId);
  const [rightId, setRightId] = useState(() => onlinePair ? (candidates.find((release) => release.id !== defaultId)?.id ?? "") : defaultId);
  const leftRelease = onlinePair ? candidates.find((r) => r.id === leftId) : undefined;
  const rightRelease = candidates.find((r) => r.id === rightId);
  const leftEvidence = useEditionEvidence(albumId, leftRelease, includeRules);
  const rightEvidence = useEditionEvidence(albumId, rightRelease, includeRules);
  useEffect(() => { heading.current?.focus(); }, []);

  const leftDetails = leftRelease && releaseDetails(leftRelease);
  const rightDetails = rightRelease && releaseDetails(rightRelease);
  const leftTracks = onlinePair ? leftEvidence.tracks : (workspace?.tracks.map(localTrack) ?? []);
  const rightTracks = rightEvidence.tracks;
  const leftLabel = t(onlinePair ? "edition.first" : "edition.local");
  const rightLabel = t(onlinePair ? "edition.second" : "edition.candidate");
  const waiting = leftEvidence.loading || rightEvidence.loading || (!onlinePair && !workspace && !workspaceError);
  const trackLabel = (label: string, count: number) => count ? t("edition.trackCount", { label, n: count }) : label;

  return (
    <section className="space-y-4" data-testid="edition-match">
      <div>
        <h3 ref={heading} tabIndex={-1} className="font-semibold focus:outline-none">{t(onlinePair ? "edition.onlinePairTitle" : "edition.title")}</h3>
        <p className="text-sm text-zinc-600 dark:text-zinc-300">{t(onlinePair ? "edition.onlinePairHelp" : "edition.previewHelp")}</p>
      </div>
      {onlinePair && candidates.length > 2 && (
        <div className="grid min-w-0 gap-2 sm:grid-cols-[20%_minmax(0,1fr)_minmax(0,1fr)] sm:gap-0">
          <div className="min-w-0 sm:col-start-2 sm:px-3">
            <EditionPicker title={leftLabel} testId="edition-first-candidate" candidates={candidates} value={leftId} other={rightId} onChange={setLeftId} />
          </div>
          <div className="min-w-0 sm:px-3">
            <EditionPicker title={rightLabel} testId="edition-second-candidate" candidates={candidates} value={rightId} other={leftId} onChange={setRightId} />
          </div>
        </div>
      )}
      {!onlinePair && candidates.length > 1 && (
        <div className="max-w-3xl">
          <EditionPicker title={t("edition.chooseCandidate")} testId="edition-candidate" candidates={candidates} value={rightId} onChange={setRightId} />
        </div>
      )}
      {rightRelease && (
        <>
          <div className="overflow-hidden rounded-control border border-zinc-200 dark:border-zinc-700">
            <table className={TABLE} data-testid="edition-facts">
              <caption className="sr-only">{t("edition.details")}</caption>
              <colgroup><col className="w-1/4 sm:w-1/5" /><col /><col /></colgroup>
              <thead className={HEADER}>
                <tr>
                  <th scope="col" className={`${CELL} font-medium`}>{t("onlineFill.colField")}</th>
                  <th scope="col" className={`${CELL} ${DIVIDER} font-medium`} data-testid="edition-left-release">
                    {leftRelease ? (
                      <ReleaseHeading release={leftRelease} title={leftLabel} matched={matched} confirmed={confirmed} />
                    ) : (
                      <>
                        <p className={MUTED}>{leftLabel}</p>
                        {workspace && <><p>{albumTitle(workspace.album)}</p><p className={MUTED}>{workspace.album.artist}</p></>}
                      </>
                    )}
                  </th>
                  <th scope="col" className={`${CELL} ${DIVIDER} bg-indigo-50 font-medium dark:bg-indigo-950/30`} data-testid="edition-preview-release">
                    <ReleaseHeading release={rightRelease} title={rightLabel} matched={matched} confirmed={confirmed} includeDetails={!onlinePair} />
                  </th>
                </tr>
              </thead>
              <tbody className={ROWS}>
                {leftDetails && rightDetails && (Object.keys(RELEASE_DETAILS) as (keyof typeof RELEASE_DETAILS)[]).map((field) => (
                  <FactRow key={field} label={t(RELEASE_DETAILS[field])} left={leftDetails[field]} right={rightDetails[field]} identifier={field === "id"} />
                ))}
                {(Object.keys(FACTS) as (keyof typeof FACTS)[]).map((tag) => {
                  const workspaceValues = onlinePair ? undefined : [...new Set(workspace?.tracks.flatMap((track) => lookup(track.tags, tag) ?? []))].filter(Boolean).join(" / ");
                  return <FactRow key={tag} label={t(FACTS[tag])} left={onlinePair ? leftEvidence.facts[tag] : workspaceValues} right={rightEvidence.facts[tag]} />;
                })}
              </tbody>
            </table>
          </div>
          {waiting && <p className="flex items-center gap-2 text-sm" role="status"><Spinner /> {t("common.loading")}</p>}
          {!onlinePair && workspaceError && <Alert tone="warn">{workspaceError}</Alert>}
          {[leftEvidence, rightEvidence].map(({error, retry, loading},i) => {
            if (!error) return null;
            const source = (i ? rightRelease : leftRelease)?.source ?? "";
            const label = i ? rightLabel : leftLabel;
            // Older comparison responses can already carry a short, public catalog status.
            if (typeof error==="object" && "code" in error && error.code==="intl.detail_bare"
              && /^(MusicBrainz|Discogs|iTunes) (unavailable|non disponibile)$/.test(t.msg(error))) {
              return <Alert key={i} tone="warn">{label} · {t.msg(error)}</Alert>;
            }
            return <ProviderIssues key={i} label={label} partial busy={loading} retry={retry}
              issues={error instanceof Error ? [] : [{source,error}]} errors={error instanceof Error ? [error] : []}/>;
          })}
          {leftRelease && !leftEvidence.loading && !leftEvidence.error && leftTracks.length === 0 && (
            <p className={MUTED}>{leftLabel} · {t("edition.noTracklist")}</p>
          )}
          {!rightEvidence.loading && !rightEvidence.error && rightTracks.length === 0 && (
            <p className={MUTED}>{onlinePair ? `${rightLabel} · ` : ""}{t("edition.noTracklist")}</p>
          )}
          {(onlinePair || (workspace && rightTracks.length > 0)) && (
            <TrackLists
              alignment={onlinePair ? undefined : rightEvidence.alignment}
              left={leftTracks}
              right={rightTracks}
              leftLabel={onlinePair ? trackLabel(leftLabel, leftTracks.length) : t("edition.localTracks", { n: leftTracks.length })}
              rightLabel={onlinePair ? trackLabel(rightLabel, rightTracks.length) : t("edition.candidateTracks", { n: rightTracks.length })}
            />
          )}
        </>
      )}
      <div className="sticky -bottom-4 -mx-5 -mb-4 flex flex-wrap justify-end gap-2 border-t border-zinc-200 bg-white px-5 py-3 dark:border-zinc-700 dark:bg-zinc-900">
        <Button onClick={onClose} data-testid="edition-cancel">{t("common.cancel")}</Button>
        {leftRelease && (
          <Button variant="primary" disabled={leftEvidence.loading} onClick={() => onChoose(leftRelease.id)} data-testid="edition-confirm-first">
            {t("edition.useFirst")}
          </Button>
        )}
        {rightRelease && (
          <Button variant="primary" disabled={rightEvidence.loading} onClick={() => onChoose(rightRelease.id)} data-testid={onlinePair ? "edition-confirm-second" : "edition-confirm"}>
            {t(onlinePair ? "edition.useSecond" : "edition.confirm")}
          </Button>
        )}
      </div>
    </section>
  );
}

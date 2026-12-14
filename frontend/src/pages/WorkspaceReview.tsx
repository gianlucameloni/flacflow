import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import type { AlbumSummary, PipelineRequest, WorkspaceVersions } from "../api/types";
import { FindingLine } from "../components/AlbumStatus";
import { PipelineDialog } from "../components/PipelineDialog";
import { SuggestionLine } from "../components/Suggestions";
import { albumStatus, type StatusItem } from "../components/statusModel";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { WorkflowButtons } from "../components/WorkflowButtons";
import { isTextEntry } from "../grid/tags";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { ReviewBulkDialog } from "./ReviewBulkDialog";

export interface ReviewItem {
  album: AlbumSummary;
  item: StatusItem;
}

export function workspaceReviewItems(albums: AlbumSummary[]) {
  const block: ReviewItem[] = [];
  const decision: ReviewItem[] = [];
  const suggestions: ReviewItem[] = [];
  for (const album of albums) {
    if (album.version_status === "excluded") continue;
    const status = albumStatus(album);
    for (const item of status.block) block.push({ album, item });
    for (const item of status.decision) decision.push({ album, item });
    for (const item of status.suggestions) suggestions.push({ album, item });
  }
  return { block, decision, suggestions };
}

const FINDING_TYPE = {
  corrupt: "workspaceReview.integrity",
  "int-error": "workspaceReview.integrity",
  tag_missing: "workspaceReview.missingTags",
  consistency: "workspaceReview.inconsistentTags",
  mixed_album_tag: "workspaceReview.inconsistentTags",
  format: "workspaceReview.tagFormats",
  disc_total: "workspaceReview.discTotals",
  mixed_format: "workspaceReview.audioFormats",
  mixed_lossy: "workspaceReview.audioFormats",
} as const;

function findingType(item: StatusItem) {
  const prefix = item.key.split(":", 1)[0] as keyof typeof FINDING_TYPE;
  return FINDING_TYPE[prefix] ?? "workspaceReview.other";
}

function AlbumContext({ album }: { album: AlbumSummary }) {
  return (
    <>
      <Link to="/album/$albumId" params={{ albumId: String(album.id) }} className="link font-medium" title={album.folder_rel}>
        {albumTitle(album)}
      </Link>
      {album.artist && <span className="text-zinc-500 dark:text-zinc-400"> · {album.artist}</span>}
      {" — "}
    </>
  );
}

function groupFindings(entries: ReviewItem[]) {
  const groups = new Map<ReturnType<typeof findingType>, ReviewItem[]>();
  for (const entry of entries) {
    const type = findingType(entry.item);
    const group = groups.get(type);
    if (group) group.push(entry);
    else groups.set(type, [entry]);
  }
  return [...groups];
}

function bulkGroups(group: ReviewItem[]) {
  const cohorts = new Map<string, ReviewItem[]>();
  for (const entry of group) {
    const { item } = entry;
    if (item.action?.type !== "apply" || item.tier !== "decision") continue;
    if (item.key !== "disc_total" && !item.key.startsWith("consistency:") && !item.key.startsWith("format:")) continue;
    const cohort = cohorts.get(item.key);
    if (cohort) cohort.push(entry);
    else cohorts.set(item.key, [entry]);
  }
  return [...cohorts].filter(([, entries]) => entries.length > 1);
}

function FindingGroups({ groups, onBulk }: {
  groups: ReturnType<typeof groupFindings>;
  onBulk?: (key: string, entries: ReviewItem[]) => void;
}) {
  const t = useT();
  return (
    <div className="card divide-y divide-zinc-200 dark:divide-zinc-800">
      {groups.map(([type, group]) => (
        <div key={type} className="space-y-2 p-3" data-testid="review-group">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">{t(type)} ({group.length})</h3>
            {onBulk && (
              <div className="flex flex-wrap gap-2">
                {bulkGroups(group).map(([key, cohort]) => (
                  <Button size="sm" key={key} onClick={() => onBulk(key, cohort)}>
                    {t("workspaceReview.bulkPreview", { tag: key === "disc_total" ? "DISCTOTAL" : key.split(":")[1]!, n: cohort.length })}
                  </Button>
                ))}
              </div>
            )}
          </div>
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800 [&>li]:py-2">
            {group.map(({ album, item }) => (
              <FindingLine stacked key={`${album.id}:${item.key}`} album={album} item={item} context={<AlbumContext album={album} />} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

interface ReviewSession {
  workspaceId?: number;
  order: string[];
  cursor: string;
}

const reviewKey = ({ album, item }: ReviewItem) => `${album.id}:${item.key}`;

function GuidedReview({ session, entries, onMove, onClose }: {
  session: ReviewSession;
  entries: ReviewItem[];
  onMove: (cursor: string, order: string[]) => void;
  onClose: () => void;
}) {
  const t = useT();
  const heading = useRef<HTMLHeadingElement>(null);
  const items = new Map(entries.map((entry) => [reviewKey(entry), entry]));
  const known = new Set(session.order);
  const order = [...session.order, ...[...items.keys()].filter((id) => !known.has(id))];
  const open = order.filter((id) => items.has(id));
  const savedIndex = order.indexOf(session.cursor);
  const id = order.slice(Math.max(0, savedIndex)).find((key) => items.has(key)) ?? open.at(-1);
  const item = id ? items.get(id) : undefined;
  const index = id ? open.indexOf(id) : -1;
  const previous = open[index - 1];
  const next = open[index + 1];

  function move(id: string) {
    onMove(id, order);
    heading.current?.focus();
  }

  useEffect(() => heading.current?.focus(), []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (isTextEntry(event.target) || document.querySelector("dialog[open]")) return;
      const target = event.key === "k" ? previous : event.key === "j" ? next : undefined;
      if (target) {
        event.preventDefault();
        move(target);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <section className="card space-y-3 p-3" data-testid="guided-review" aria-labelledby="guided-review-title">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold focus-visible:outline focus-visible:outline-indigo-600" id="guided-review-title" ref={heading} tabIndex={-1}>
          {t("workspaceReview.guided")}
        </h2>
        <Button size="sm" variant="ghost" onClick={onClose}>{t("workspaceReview.showList")}</Button>
      </div>
      {item ? (
        <>
          <p className="text-sm text-zinc-500 dark:text-zinc-400" role="status">
            {t("workspaceReview.position", { position: index + 1, total: open.length })}
          </p>
          <ul>
            <FindingLine stacked key={id} album={item.album} item={item.item} context={<AlbumContext album={item.album} />} onApplied={next ? () => move(next) : undefined} />
          </ul>
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" disabled={!previous} aria-keyshortcuts="K" onClick={() => previous && move(previous)}>
              {t("workspaceReview.previous")} <kbd aria-hidden>K</kbd>
            </Button>
            <Button size="sm" disabled={!next} aria-keyshortcuts="J" onClick={() => next && move(next)}>
              {t("workspaceReview.next")} <kbd aria-hidden>J</kbd>
            </Button>
          </div>
        </>
      ) : <p className="text-sm">{t("workspaceReview.empty")}</p>}
    </section>
  );
}

export function WorkspaceReview({ workspaceId, flowSlot, albums, review, versions, onCompare }: {
  workspaceId?: number;
  flowSlot: HTMLElement | null;
  albums: AlbumSummary[];
  review: ReturnType<typeof workspaceReviewItems>;
  versions: WorkspaceVersions["groups"];
  onCompare: (index: number) => void;
}) {
  const t = useT();
  const [bulk, setBulk] = useState<{ key: string; entries: ReviewItem[] } | null>(null);
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const readyForRules = albums.filter((album) => !album.version_status);
  const pending = readyForRules.some((album) => album.pipeline_pending);
  const byId = new Map(albums.map((album) => [album.id, album]));
  const [session, setSession] = usePersistentState<ReviewSession | null>("flacflow.review.session", null);
  const active = session?.workspaceId === workspaceId ? session : null;
  const blocks = groupFindings(review.block);
  const decisions = groupFindings(review.decision);
  const entries = [...blocks, ...decisions].flatMap(([, items]) => items);
  const start = () => {
    const order = entries.map(reviewKey);
    if (order[0]) setSession({ workspaceId, order, cursor: order[0] });
  };
  return (
    <div className="space-y-4" data-testid="workspace-review">
      {albums.length > 0 && (
        <WorkflowButtons
          slot={flowSlot}
          onRun={() => readyForRules.length > 0
            ? setRequest({ album_ids: readyForRules.map((album) => album.id) })
            : onCompare(0)}
          runDisabled={readyForRules.length === 0 && versions.length === 0}
          title={t("workspace.runRulesOnAlbumsN", { n: 0 })}
        />
      )}
      <p className="text-sm font-medium" role="status">
        {t("workspaceReview.blockCount", { n: review.block.length })} · {t("workspaceReview.decisionCount", { n: review.decision.length + versions.length })}
      </p>
      {versions.length > 0 && (
        <section className="space-y-2" aria-labelledby="workspace-review-versions" data-testid="review-versions">
          <h2 id="workspace-review-versions" className="text-sm font-semibold">{t("versions.reviewTitle")}</h2>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">{t("versions.reviewHelp")}</p>
          <ul className="card divide-y divide-zinc-100 dark:divide-zinc-800">
            {versions.map((group, index) => {
              const album = byId.get(group.album_ids[0]!);
              return (
                <li key={group.token} className="flex flex-wrap items-center justify-between gap-2 p-3">
                  <span>{album && [album.artist, albumTitle(album)].filter(Boolean).join(" — ")} · {t("count.album", { n: group.album_ids.length })}</span>
                  <Button size="sm" onClick={() => onCompare(index)}>{t("versions.compare")}</Button>
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {active ? (
        <GuidedReview
          entries={entries}
          session={active}
          onMove={(cursor, order) => setSession({ workspaceId, cursor, order })}
          onClose={() => setSession(null)}
        />
      ) : entries.length > 0 && <Button variant="primary" size="sm" onClick={start}>{t("workspaceReview.startGuided")}</Button>}
      {!active && review.block.length > 0 && (
        <section className="space-y-2" aria-labelledby="workspace-review-blocks" data-testid="review-blocks">
          <h2 id="workspace-review-blocks" className="text-sm font-semibold">{t("workspaceReview.blocks")}</h2>
          <FindingGroups groups={blocks} />
        </section>
      )}
      {!active && review.decision.length > 0 && (
        <section className="space-y-2" aria-labelledby="workspace-review-decisions" data-testid="review-decisions">
          <h2 id="workspace-review-decisions" className="text-sm font-semibold">{t("workspaceReview.decisions")}</h2>
          <FindingGroups groups={decisions} onBulk={(key, entries) => setBulk({ key, entries })} />
        </section>
      )}
      {!active && entries.length === 0 && versions.length === 0 && (
        <EmptyState title={t("workspaceReview.empty")}>{pending ? t("workspaceReview.pending") : undefined}</EmptyState>
      )}
      {review.suggestions.length > 0 && (
        <section className="space-y-2" data-testid="review-suggestions">
          <h2 className="text-sm font-semibold">{t("status.suggestions")} ({review.suggestions.length})</h2>
          <ul className="card space-y-2 p-3">
            {review.suggestions.map(({ album, item }) => (
              <SuggestionLine key={`${album.id}:${item.key}`} album={album} item={item} context={<AlbumContext album={album} />} />
            ))}
          </ul>
        </section>
      )}
      {bulk && <ReviewBulkDialog findingKey={bulk.key} albums={bulk.entries.map(({ album }) => album)} onClose={() => setBulk(null)} />}
      <PipelineDialog request={request} title={t("workspace.runRulesOnAllAlbums")} onClose={() => setRequest(null)} />
    </div>
  );
}

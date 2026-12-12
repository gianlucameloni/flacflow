import { Link } from "@tanstack/react-router";
import { useState } from "react";
import type { AlbumSummary, PipelineRequest } from "../api/types";
import { FindingLine } from "../components/AlbumStatus";
import { PipelineDialog } from "../components/PipelineDialog";
import { SuggestionLine } from "../components/Suggestions";
import { albumStatus, type StatusItem } from "../components/statusModel";
import { EmptyState } from "../components/ui/EmptyState";
import { WorkflowButtons } from "../components/WorkflowButtons";
import { useT } from "../i18n";
import { albumTitle } from "../lib";

export interface ReviewItem {
  album: AlbumSummary;
  item: StatusItem;
}

export function workspaceReviewItems(albums: AlbumSummary[]) {
  const block: ReviewItem[] = [];
  const decision: ReviewItem[] = [];
  const suggestions: ReviewItem[] = [];
  for (const album of albums) {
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

function FindingGroups({ entries }: { entries: ReviewItem[] }) {
  const t = useT();
  const groups = new Map<ReturnType<typeof findingType>, ReviewItem[]>();
  for (const entry of entries) {
    const type = findingType(entry.item);
    const group = groups.get(type);
    if (group) group.push(entry);
    else groups.set(type, [entry]);
  }
  return (
    <div className="card divide-y divide-zinc-200 dark:divide-zinc-800">
      {[...groups].map(([type, group]) => (
        <div key={type} className="space-y-2 p-3" data-testid="review-group">
          <h3 className="text-sm font-semibold">{t(type)} ({group.length})</h3>
          <ul className="space-y-2">
            {group.map(({ album, item }) => (
              <FindingLine key={`${album.id}:${item.key}`} album={album} item={item} context={<AlbumContext album={album} />} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

export function WorkspaceReview({ flowSlot, albums, review }: { flowSlot: HTMLElement | null; albums: AlbumSummary[]; review: ReturnType<typeof workspaceReviewItems> }) {
  const t = useT();
  const [request, setRequest] = useState<PipelineRequest | null>(null);
  const pending = albums.some((album) => album.pipeline_pending);
  return (
    <div className="space-y-4" data-testid="workspace-review">
      {albums.length > 0 && (
        <WorkflowButtons
          slot={flowSlot}
          onRun={() => setRequest({ album_ids: albums.map((album) => album.id) })}
          title={t("workspace.runRulesOnAlbumsN", { n: 0 })}
        />
      )}
      <p className="text-sm font-medium" role="status">
        {t("workspaceReview.blockCount", { n: review.block.length })} · {t("workspaceReview.decisionCount", { n: review.decision.length })}
      </p>
      {review.block.length > 0 && (
        <section className="space-y-2" aria-labelledby="workspace-review-blocks" data-testid="review-blocks">
          <h2 id="workspace-review-blocks" className="text-sm font-semibold">{t("workspaceReview.blocks")}</h2>
          <FindingGroups entries={review.block} />
        </section>
      )}
      {review.decision.length > 0 && (
        <section className="space-y-2" aria-labelledby="workspace-review-decisions" data-testid="review-decisions">
          <h2 id="workspace-review-decisions" className="text-sm font-semibold">{t("workspaceReview.decisions")}</h2>
          <FindingGroups entries={review.decision} />
        </section>
      )}
      {review.block.length + review.decision.length === 0 && (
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
      <PipelineDialog request={request} title={t("workspace.runRulesOnAllAlbums")} onClose={() => setRequest(null)} />
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { History } from "lucide-react";
import { useState, useSyncExternalStore } from "react";
import { api } from "../api/client";
import { pendingHistory, refreshAfterHistory, subscribeHistory } from "../api/historyQueue";
import type { TimelineEntry, TimelineTrackDiff } from "../api/types";
import { applyHistoryResult } from "../hooks/useHistory";
import { useT } from "../i18n";
import { fmtDateTime } from "../i18n/format";
import { TagDiffLine } from "./DiffView";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

const INITIAL_STATE = { seq: 0, label: null, revision: "", created_at: "" };

function TrackDiff({ item }: { item: TimelineTrackDiff }) {
  const t = useT();
  const pictures = item.pictures;
  const placement = ({ name, album_id, position }: NonNullable<TimelineTrackDiff["album"]>["before"]) =>
    t("editTimeline.albumPosition", { album: name || `#${album_id}`, n: position + 1 });

  return (
    <li className="space-y-2 py-2">
      <div className="break-all font-mono text-xs font-medium">{item.rel_path}</div>
      {item.tags.map((diff) => <TagDiffLine key={diff.key} e={diff} showRemoval />)}
      {pictures && (
        <dl className="grid grid-cols-2 gap-3 text-xs">
          {(["before", "after"] as const).map((side) => (
            <div key={side}>
              <dt className="mb-1 font-medium">{t(side === "before" ? "editTimeline.picturesBefore" : "editTimeline.picturesAfter")}</dt>
              <dd className="flex flex-wrap gap-1">
                {pictures[side].map((picture, i) => (
                  <img key={i} src={api.pictureUrl(picture.hash)} alt={t("editTimeline.picture")} loading="lazy"
                    className="h-10 w-10 rounded-chip object-contain" />
                ))}
                {!pictures[side].length && t("workspace.noCover")}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {item.album && (
        <p className="break-words text-xs">{placement(item.album.before)} → {placement(item.album.after)}</p>
      )}
    </li>
  );
}

function TimelineDetails({ entry }: { entry: TimelineEntry }) {
  const t = useT();
  const [offset, setOffset] = useState(0);
  const details = useQuery({
    queryKey: ["timeline-details", entry.revision, offset],
    queryFn: () => api.timelineDetails(entry, offset),
  });
  const result = details.data;
  return (
    <section className="space-y-2" aria-label={t("editTimeline.details")} data-testid="timeline-details">
      <h3 className="font-semibold">{t("editTimeline.details")}</h3>
      {details.error && <Alert tone="error">{details.error.message}</Alert>}
      {details.isPending && <p role="status" className="text-sm">{t("common.loading")}</p>}
      {result && (
        <>
          {result.total === 0 && <p className="text-sm">{t("editTimeline.noDetails")}</p>}
          <ul className="divide-y divide-zinc-200 dark:divide-zinc-700">
            {result.items.map((item) => <TrackDiff item={item} key={item.track_id} />)}
          </ul>
          {(offset > 0 || offset + result.items.length < result.total) && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>
                {t("editTimeline.previousTracks")}
              </Button>
              <span>{t("editTimeline.shownTracks", { start: offset + 1, end: offset + result.items.length, total: result.total })}</span>
              <Button size="sm" disabled={offset + result.items.length >= result.total} onClick={() => setOffset(offset + result.items.length)}>
                {t("editTimeline.nextTracks")}
              </Button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

export function EditTimeline({ workspaceId }: { workspaceId: number }) {
  const t = useT();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [revision, setRevision] = useState<string | null>(null);
  const pending = useSyncExternalStore(subscribeHistory, pendingHistory);
  const query = useQuery({
    queryKey: ["edit-timeline", workspaceId],
    queryFn: api.editTimeline,
    enabled: open && pending === null,
  });
  const move = useMutation({
    mutationFn: api.moveTimeline,
    onSuccess: (result) => applyHistoryResult(qc, result),
    onSettled: () => refreshAfterHistory(qc, true),
  });
  const state = query.data?.workspace_id === workspaceId ? query.data : undefined;
  const entries = [...(state?.items ?? [])].reverse().concat(INITIAL_STATE);
  const current = entries.find((entry) => entry.seq === state?.cursor);
  const target = entries.find((entry) => entry.revision === revision) ?? current;
  const steps = target && state ? target.seq - state.cursor : 0;

  const close = () => {
    setOpen(false);
    setRevision(null);
    move.reset();
  };
  return (
    <>
      <Button icon={History} iconOnly label={t("editTimeline.title")} aria-haspopup="dialog"
        data-testid="edit-timeline-button" onClick={() => setOpen(true)} />
      <Dialog
        open={open}
        title={t("editTimeline.title")}
        onClose={close}
        busy={move.isPending}
        testId="edit-timeline"
        size="lg"
        footer={
          <>
            <Button onClick={close} disabled={move.isPending}>{t("common.close")}</Button>
            {steps !== 0 && (
              <Button variant="primary" disabled={move.isPending || !!pending || query.isFetching || !!query.error}
                onClick={() => {
                  if (!target || !state?.head_revision || pendingHistory()) return;
                  move.mutate({
                    workspace_id: state.workspace_id, cursor: state.cursor, head_revision: state.head_revision, target: target.seq,
                  });
                }}>
                {t(steps < 0 ? "editTimeline.undoN" : "editTimeline.redoN", { n: Math.abs(steps) })}
              </Button>
            )}
          </>
        }
      >
        {query.error && <Alert tone="error">{query.error.message}</Alert>}
        {move.error && <Alert tone="error">{move.error.message}</Alert>}
        {!state && !query.error && <p role="status" className="text-sm">{t("common.loading")}</p>}
        {state && state.items.length === 0 && <p className="text-sm">{t("editTimeline.empty")}</p>}
        {state && state.items.length > 0 && (
          <>
            <ol className="max-h-60 space-y-0.5 overflow-y-auto" aria-label={t("editTimeline.states")}>
              {entries.map((entry) => (
                <li key={entry.revision}>
                  <Button
                    variant={entry === target ? "secondary" : "ghost"}
                    className="w-full !justify-start text-left"
                    aria-pressed={entry === target}
                    aria-current={entry === current ? "step" : undefined}
                    onClick={() => setRevision(entry.revision)}
                    data-testid={`edit-state-${entry.seq}`}
                  >
                    <span className="min-w-0 flex-1 truncate">{entry.seq === 0 ? t("editTimeline.initial") : t.msg(entry.label)}</span>
                    {entry.created_at && <time dateTime={entry.created_at} className="hidden text-xs font-normal text-zinc-500 sm:inline">
                      {fmtDateTime(entry.created_at)}
                    </time>}
                    <span className="text-xs font-normal">
                      {t(entry === current ? "editTimeline.current" : entry.seq > state.cursor ? "editTimeline.redoable" : "editTimeline.applied")}
                    </span>
                  </Button>
                </li>
              ))}
            </ol>
            {target && target.seq > 0 && <TimelineDetails key={target.revision} entry={target} />}
          </>
        )}
      </Dialog>
    </>
  );
}

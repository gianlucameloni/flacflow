import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import type { AlbumSummary, ReviewCorrection, TagDiffEntry } from "../api/types";
import { TagDiffLine } from "../components/DiffView";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { Spinner } from "../components/ui/Spinner";
import { toastUndoable } from "../hooks/useHistory";
import { useT } from "../i18n";
import { albumTitle } from "../lib";

function valueChanges(row: ReviewCorrection) {
  const grouped = new Map<string, { diff: TagDiffEntry; tracks: number }>();
  for (const track of row.values) {
    for (const diff of track.tags) {
      const key = JSON.stringify(diff);
      const group = grouped.get(key);
      if (group) group.tracks++;
      else grouped.set(key, { diff, tracks: 1 });
    }
  }
  return [...grouped];
}

export function ReviewBulkDialog({ findingKey, albums, onClose }: {
  findingKey: string;
  albums: AlbumSummary[];
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const preview = useMutation({
    meta: { inline: true },
    mutationFn: () => api.previewReviewCorrections(findingKey, albums.map((album) => album.id)),
  });
  const apply = useMutation({
    meta: { inline: true },
    mutationFn: (items: { album_id: number; token: string }[]) => api.applyReviewCorrections(findingKey, items),
    onSuccess: (res) => {
      void qc.invalidateQueries();
      toastUndoable(qc, res, t("workspaceReview.bulkDone"));
      onClose();
    },
  });
  const loadPreview = preview.mutate;
  useEffect(() => loadPreview(), [loadPreview]);

  const stale = apply.error instanceof ApiError && apply.error.status === 409;
  const items = (preview.data?.items ?? []).filter((row) => selected.has(row.album_id));
  const refresh = () => {
    apply.reset();
    setSelected(new Set());
    loadPreview();
  };

  return (
    <Dialog
      enterPrimary
      open
      title={t("workspaceReview.bulkTitle")}
      subtitle={t("workspaceReview.bulkSelect")}
      size="lg"
      testId="review-bulk-dialog"
      onClose={onClose}
      busy={apply.isPending}
      footer={
        <>
          <Button onClick={onClose} disabled={apply.isPending}>{t("common.cancel")}</Button>
          {(stale || preview.isError) && <Button onClick={refresh}>{t("workspaceReview.bulkRefresh")}</Button>}
          <Button
            variant="primary"
            disabled={items.length === 0 || stale || apply.isPending || preview.isPending}
            onClick={() => apply.mutate(items.map(({ album_id, token }) => ({ album_id, token })))}
          >
            {t("workspaceReview.bulkApply", { n: items.length })}
          </Button>
        </>
      }
    >
      {preview.isPending && <p className="flex items-center gap-2 text-sm" role="status"><Spinner /> {t("common.loading")}</p>}
      {preview.error && <Alert tone="error">{preview.error.message}</Alert>}
      {apply.error && <Alert tone="error">{apply.error.message}</Alert>}
      {preview.data && preview.data.items.length < albums.length && <Alert tone="warn">{t("workspaceReview.bulkUnavailable")}</Alert>}
      {preview.data?.items.map((row) => {
        const album = albums.find((a) => a.id === row.album_id)!;
        return (
          <section className="rounded-chip border border-zinc-200 p-3 dark:border-zinc-700" key={row.album_id} data-testid="review-bulk-album">
            <label className="flex flex-wrap items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={selected.has(row.album_id)}
                disabled={stale || apply.isPending}
                onChange={(event) => {
                  const checked = event.currentTarget.checked;
                  setSelected((previous) => {
                    const next = new Set(previous);
                    if (checked) next.add(row.album_id);
                    else next.delete(row.album_id);
                    return next;
                  });
                }}
              />
              <span className="font-medium">{albumTitle(album)}</span>
              <span className="text-zinc-500 dark:text-zinc-400">{t.msg(row.label)}</span>
            </label>
            <ul className="ml-5 mt-2 space-y-1">
              {valueChanges(row).map(([key, { diff, tracks }]) => (
                <li className="flex flex-wrap items-center gap-2" key={key}>
                  <TagDiffLine e={diff} />
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("count.track", { n: tracks })}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </Dialog>
  );
}

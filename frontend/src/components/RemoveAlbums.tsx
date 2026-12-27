import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary, TrackRow } from "../api/types";
import { markWorkspaceClosed } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { usePlayer } from "./Player";
import { toast } from "./Toast";
import { Button } from "./ui/Button";

export function RemoveAlbums({ workspaceId, selected, tracks, onDone }: {
  workspaceId: number;
  selected: AlbumSummary[];
  tracks: Pick<TrackRow, "id" | "album_id">[];
  onDone: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const player = usePlayer();
  type Preview = Awaited<ReturnType<typeof api.previewRemoveAlbums>>;
  const [dialog, setDialog] = useState<{ albums: AlbumSummary[]; plan: Preview } | null>(null);
  const review = useMutation({
    mutationFn: (albums: AlbumSummary[]) => api.previewRemoveAlbums(workspaceId, albums.map((a) => a.id)),
    onSuccess: (plan, albums) => setDialog({ albums, plan }),
  });
  const remove = useMutation({
    mutationFn: ({ albums, plan }: NonNullable<typeof dialog>) =>
      api.removeAlbums(workspaceId, albums.map((a) => a.id), plan.token),
    onError: () => {
      setDialog(null);
      void qc.invalidateQueries({ queryKey: ["albums"] });
    },
    onSuccess: ({ closed, removed }, { albums }) => {
      const current = player.current;
      const trackId = current?.sourceTrackId ?? (current?.audioUrl ? undefined : current?.id);
      const ids = new Set(albums.map((a) => a.id));
      if (trackId != null && (closed || tracks.some((track) => track.id === trackId && ids.has(track.album_id)))) player.close();
      setDialog(null);
      onDone();
      if (closed) markWorkspaceClosed(qc);
      void qc.invalidateQueries();
      toast(t("workspace.removedAlbums", { n: removed }));
    },
  });
  return <>
    <Button size="sm" data-testid="remove-albums" disabled={!selected.length || review.isPending || remove.isPending}
      onClick={() => review.mutate(selected)}>{t("workspace.removeAlbums")}</Button>
    {dialog && <ConfirmDialog open danger
      title={t("workspace.removeTitle", { n: dialog.albums.length })}
      message={<div className="space-y-3">
        <p>{t("workspace.removeHelp", { n: dialog.plan.track_count })}</p>
        {dialog.plan.processed_sources > 0 && <p>{t("purchases.removeHint")}</p>}
        <ul className="max-h-40 list-disc overflow-auto pl-5">
          {dialog.albums.map((album) => <li className="wrap-anywhere" key={album.id}>{albumTitle(album)} · {album.folder_rel}</li>)}
        </ul>
        {dialog.plan.unexported > 0 && <p className="font-medium text-amber-700 dark:text-amber-300">
          {t("workspace.removePending", { n: dialog.plan.unexported })}
        </p>}
        {dialog.plan.close ? <p>{t("workspace.removeCloses")}</p> :
          dialog.plan.reset_history && <p>{t("workspace.removeHistory")}</p>}
      </div>}
      confirmLabel={t("workspace.removeAlbums")} busy={remove.isPending}
      onConfirm={() => remove.mutate(dialog)} onCancel={() => setDialog(null)} />}
  </>;
}

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { translate, useT } from "../i18n";
import { Crop, Equal } from "lucide-react";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { toast } from "./Toast";
import { Button } from "./ui/Button";

/** «Uniforma a «X»»: overwrite the tag on every track of the album (one undoable changeset). */
export function useUniformFix(album: AlbumSummary) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (fix: { tag: string; values: string[] }) => api.uniformTag(album.id, fix.tag, fix.values),
    onSuccess: (_d, fix) => {
      void qc.invalidateQueries();
      toastUndoable(qc, translate("workspace.uniformedTo", { tag: fix.tag, values: fix.values.join(" / ") }));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
}

/** «Ritaglia in quadrato»: the largest centred square of the album's front cover, as one undoable change. */
export function CropButton({ crop }: { crop: { hash: string; track_ids: number[] } }) {
  const t = useT();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.cropPictures({ track_ids: crop.track_ids, hash: crop.hash }),
    onSuccess: () => {
      void qc.invalidateQueries();
      toastUndoable(qc, translate("crop.done"));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  return (
    <Button size="sm" icon={Crop} disabled={m.isPending} onClick={() => m.mutate()} data-testid="crop-square" title={t("crop.squareHint")}>
      {t("crop.square")}
    </Button>
  );
}

/** «Imposta DISCTOTAL a n»: DISCTOTAL (and TOTALDISCS, `n/total` DISCNUMBER) on every track, one undoable changeset. */
export function DiscTotalButton({ album, total }: { album: AlbumSummary; total: number }) {
  const t = useT();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.setDiscTotal(album.id, total),
    onSuccess: () => {
      void qc.invalidateQueries();
      toastUndoable(qc, translate("workspace.setDiscTotalDone", { total }));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  return (
    <Button size="sm" icon={Equal} disabled={m.isPending} onClick={() => m.mutate()} data-testid="disc-total-fix" title={t("workspace.setDiscTotalHint")}>
      {t("workspace.setDiscTotal", { total })}
    </Button>
  );
}

export const fixLabel = (fix: { values: string[] }) => translate("workspace.uniformTo", { values: fix.values.join(" / ") });

export function FixButton({ album, fix }: { album: AlbumSummary; fix: { tag: string; values: string[] } }) {
  const t = useT();
  const m = useUniformFix(album);
  return (
    <Button size="sm" icon={Equal} disabled={m.isPending} onClick={() => m.mutate(fix)} data-testid="uniform-fix" title={t("workspace.setTagOnAlbum", { tag: fix.tag })}>
      {fixLabel(fix)}
    </Button>
  );
}

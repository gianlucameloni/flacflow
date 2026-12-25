import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import { refreshAfterHistory } from "../api/historyQueue";
import type { AlbumGroupingMode } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";

export function AlbumGroupingDialog({ onClose, onApplied }: { onClose: () => void; onApplied: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [mode, setMode] = useState<AlbumGroupingMode>("folder");
  const preview = useMutation({ meta: { inline: true }, mutationFn: api.previewAlbumGrouping });
  const apply = useMutation({
    meta: { inline: true },
    mutationFn: ({ token, mode }: { token: string; mode: AlbumGroupingMode }) => api.applyAlbumGrouping(mode, token),
    onSuccess: (res) => {
      refreshAfterHistory(qc, true);
      toastUndoable(qc, res, t("albumGrouping.applied"));
      onApplied();
    },
  });
  const loading = preview.isPending || apply.isPending;
  const result = preview.data;
  const stale = apply.error instanceof ApiError && apply.error.code === "album_grouping.stale";
  const showPreview = () => {
    apply.reset();
    preview.mutate(mode);
  };

  return (
    <Dialog
      enterPrimary
      open
      onClose={onClose}
      busy={apply.isPending}
      title={t("albumGrouping.title")}
      subtitle={t("albumGrouping.subtitle")}
      testId="album-grouping-dialog"
      footer={
        <>
          <Button onClick={onClose} disabled={apply.isPending}>{t("common.cancel")}</Button>
          <Button onClick={showPreview} disabled={loading}>{t("common.preview")}</Button>
          <Button
            variant="primary"
            disabled={loading || stale || !result?.changed}
            onClick={() => result && apply.mutate(result)}
          >
            {t("common.apply")}
          </Button>
        </>
      }
    >
      <fieldset className="space-y-2" disabled={loading}>
        <legend className="mb-1 text-sm font-medium">{t("albumGrouping.method")}</legend>
        {(["folder", "tags"] as const).map((value) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="album-grouping"
              checked={mode === value}
              onChange={() => { setMode(value); preview.reset(); apply.reset(); }}
            />
            {t(value === "folder" ? "albumGrouping.folder" : "albumGrouping.tags")}
          </label>
        ))}
      </fieldset>
      {preview.isPending && <p className="flex items-center gap-2 text-sm" role="status"><Spinner /> {t("common.loading")}</p>}
      {preview.error && <Alert tone="error">{preview.error.message}</Alert>}
      {apply.error && <Alert tone="error">{apply.error.message}</Alert>}
      {result && (
        <div className="mt-3 space-y-3" data-testid="album-grouping-preview">
          <p className="text-sm font-medium">
            {result.changed
              ? t("albumGrouping.counts", { before: t("count.album", { n: result.before }), after: t("count.album", { n: result.after }) })
              : t("workspace.noChanges")}
          </p>
          {result.warnings.map(({ path, message }) => (
            <Alert key={path} tone="warn">
              <div className="break-all font-medium">{path || t("common.folder")}</div>
              {t.msg(message)}
            </Alert>
          ))}
          {result.folders.map(({ path, groups }) => (
            <section key={path} className="space-y-2 rounded-chip border border-zinc-200 p-3 text-sm dark:border-zinc-700">
              <h3 className="break-all font-medium">{path || t("common.folder")}</h3>
              {groups.map((group, index) => (
                <details key={index}>
                  <summary className="cursor-pointer">
                    {[group.name || t("common.album"), group.artist, t("count.track", { n: group.tracks.length })].filter(Boolean).join(" · ")}
                  </summary>
                  <ul className="ml-4 mt-1 list-disc break-all text-xs text-zinc-500 dark:text-zinc-400">
                    {group.tracks.map((path, trackIndex) => <li key={trackIndex}>{path}</li>)}
                  </ul>
                </details>
              ))}
            </section>
          ))}
        </div>
      )}
    </Dialog>
  );
}

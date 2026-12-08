import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { DiffView } from "./DiffView";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";
import { useT } from "../i18n";

interface Props {
  /** null = closed */
  request: PipelineRequest | null;
  title?: string;
  onClose: () => void;
  /** called after the pipeline was applied (before onClose) */
  onApplied?: () => void;
}

/** Preview of "Esegui pipeline…": diff grouped by album/track + warnings, then Applica. */
export function PipelineDialog({ request, title, onClose, onApplied }: Props) {
  const t = useT();
  const qc = useQueryClient();
  const open = request !== null;

  const preview = useQuery({
    queryKey: ["pipeline-preview", request],
    queryFn: () => api.previewPipeline(request as PipelineRequest),
    enabled: open,
    staleTime: 0,
    gcTime: 0,
  });
  const apply = useMutation({
    meta: { inline: true },
    mutationFn: () => api.applyPipeline({ ...(request as PipelineRequest), token: preview.data!.token }),
    onSuccess: () => {
      void qc.invalidateQueries();
      onApplied?.();
      onClose();
    },
  });
  const stale = apply.error instanceof ApiError && apply.error.status === 409;
  const data = preview.data;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title ?? t("common.runPipeline")}
      subtitle={
        data
          ? t("workspace.pipelineSummary", { tracks: t("count.track", { n: data.changed_tracks }), albums: t("count.album", { n: data.albums.length }), warnings: t("count.warning", { n: data.warning_count }) })
          : undefined
      }
      size="lg"
      busy={apply.isPending}
      footer={
        <>
          <Button onClick={onClose} disabled={apply.isPending}>
            {t("common.cancel")}
          </Button>
          <Button
            variant="primary"
            disabled={!data || data.changed_tracks === 0 || apply.isPending || preview.isFetching}
            onClick={() => apply.mutate()}
          >
            {t("common.apply")}
          </Button>
        </>
      }
    >
      {preview.isLoading && (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
          <Spinner /> {t("export.computingThePreview")}
        </p>
      )}
      {preview.error && <Alert tone="error">{preview.error.message}</Alert>}
      {apply.error && (
        <Alert tone="error">
          {apply.error.message}{" "}
          {stale && (
            <button
              className="link font-medium underline"
              onClick={() => {
                apply.reset();
                void preview.refetch();
              }}
            >
              {t("export.regeneratePreview")}
            </button>
          )}
        </Alert>
      )}
      {data && <DiffView albums={data.albums} />}
    </Dialog>
  );
}

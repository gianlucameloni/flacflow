import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { DiffView } from "./DiffView";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";
import { useProviders } from "./ProviderPicker";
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
  const providers = useProviders();
  // the provider chosen per album in this dialog; the others run with their effective one (assigned, else suggested)
  const [choices, setChoices] = useState<Record<number, number | null>>({});
  const [trace, setTrace] = useState(false);
  useEffect(() => {
    setChoices({});
    setTrace(false);
  }, [request]);
  const full: PipelineRequest | null = request && Object.keys(choices).length > 0 ? { ...request, providers: choices } : request;

  const preview = useQuery({
    queryKey: ["pipeline-preview", full, trace],
    queryFn: () => api.previewPipeline({ ...full, ...(trace ? { trace: true } : {}) }),
    enabled: open,
    staleTime: 0,
    gcTime: 0,
    placeholderData: keepPreviousData,
  });
  const apply = useMutation({
    meta: { inline: true },
    mutationFn: () => api.applyPipeline({ ...(full as PipelineRequest), token: preview.data!.token }),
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
      title={title ?? t("common.runRules")}
      subtitle={
        data
          ? t("workspace.rulesSummary", { tracks: t("count.track", { n: data.changed_tracks }), albums: t("count.album", { n: data.albums.length }), warnings: data.decision_count > 0 ? t("status.decide", { n: data.decision_count }) : t("status.nothingToDecide") })
          : undefined
      }
      size="lg"
      busy={apply.isPending}
      footer={
        <>
          <Link to="/settings" search={{ tab: "albums", section: "rules" }} className="link mr-auto self-center text-sm" onClick={onClose} data-testid="pipeline-edit-rules">
            {t("settingsSec.editRules")}
          </Link>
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
      {data && (
        <>
          <Button size="sm" aria-pressed={trace} data-testid="pipeline-trace-toggle" onClick={() => setTrace(!trace)}>
            {t(trace ? "rules.hideTrace" : "rules.showTrace")}
          </Button>
          {trace && preview.isFetching && (
            <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status">
              <Spinner /> {t("common.loading")}
            </p>
          )}
          <DiffView
            albums={data.albums}
            showTrace={trace && !preview.isPlaceholderData}
            providers={{ list: providers.data?.providers ?? [], onChange: (albumId, pid) => setChoices({ ...choices, [albumId]: pid }) }}
          />
        </>
      )}
    </Dialog>
  );
}

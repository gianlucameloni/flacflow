import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { totals } from "./pipelineDiff";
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
  const full: PipelineRequest | null =
    request && Object.keys(choices).length > 0 ? { ...request, providers: { ...request.providers, ...choices } } : request;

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
  const resetApply = apply.reset;
  useEffect(() => {
    setChoices({});
    setTrace(false);
    resetApply();
  }, [request, resetApply]);
  const stale = apply.error instanceof ApiError && apply.error.status === 409;
  const data = preview.data;
  const { tags, pictures, profiles } = totals(data?.albums ?? []);

  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onClose}
      title={title ?? t("common.runRules")}
      subtitle={
        data
          ? t("workspace.rulesSummary", {
              tracks: t("count.track", { n: data.changed_tracks }),
              albums: t("count.album", { n: data.albums.length }),
              warnings: data.decision_count > 0 ? t("status.decide", { n: data.decision_count }) : t("status.nothingToDecide"),
            })
          : undefined
      }
      size="full"
      testId="pipeline-dialog"
      className="!max-w-[min(96vw,72rem)] wrap-anywhere @container
        [&>[data-dialog-header]]:shrink-0 [&>[data-dialog-header]]:max-h-[25dvh] [&>[data-dialog-header]]:overflow-auto
        [&>[data-dialog-footer]]:max-h-[40dvh] [&>[data-dialog-footer]]:overflow-auto
        max-sm:[&>[data-dialog-header]]:p-2 max-sm:[&>[data-dialog-body]]:px-3 max-sm:[&>[data-dialog-footer]]:p-2"
      busy={apply.isPending}
      footer={
        <>
          <div className="contents @max-[20em]:block @max-[20em]:w-full @max-[20em]:max-h-[18dvh] @max-[20em]:overflow-auto">
            {data && data.changed_tracks > 0 && (
              <div className="mr-auto min-w-0 text-xs sm:flex-1" data-testid="pipeline-total">
                <strong>
                  {t("pipeDiff.total")} · {t("count.track", { n: data.changed_tracks })}
                  {tags > 0 && " · " + t("pipeDiff.tags", { n: tags })}
                  {pictures > 0 && " · " + t("pipeDiff.images", { n: pictures })}
                  {profiles > 0 && " · " + t("pipeDiff.profiles", { n: profiles })}
                </strong>
                <p className="text-zinc-600 dark:text-zinc-400">{t("pipeDiff.hint")}</p>
              </div>
            )}
            <Link
              to="/settings"
              search={{ tab: "albums", section: "rules" }}
              className="link mr-auto self-center text-sm"
              disabled={apply.isPending}
              onClick={onClose}
              data-testid="pipeline-edit-rules"
            >
              {t("settingsSec.editRules")}
            </Link>
          </div>
          <Button className="@max-[20em]:px-1" onClick={onClose} disabled={apply.isPending}>
            {t("common.cancel")}
          </Button>
          <Button
            variant="primary"
            className="@max-[20em]:px-1"
            disabled={
              !data ||
              data.changed_tracks === 0 ||
              apply.isPending ||
              preview.isFetching ||
              preview.isPlaceholderData ||
              preview.isError ||
              stale
            }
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
      {preview.error && (
        <Alert tone="error">
          {preview.error.message}{" "}
          <button className="link" disabled={preview.isFetching} onClick={() => void preview.refetch()}>
            {t("export.regeneratePreview")}
          </button>
        </Alert>
      )}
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
          <Button
            size="sm"
            disabled={apply.isPending}
            aria-pressed={trace}
            data-testid="pipeline-trace-toggle"
            onClick={() => setTrace(!trace)}
          >
            {t(trace ? "rules.hideTrace" : "rules.showTrace")}
          </Button>
          {preview.isFetching && (
            <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status">
              <Spinner /> {t("common.loading")}
            </p>
          )}
          <DiffView
            albums={data.albums}
            showTrace={trace && !preview.isPlaceholderData}
            providers={{
              disabled: apply.isPending || preview.isPlaceholderData,
              list: providers.data?.providers ?? [],
              onChange: (albumId, pid) => {
                apply.reset();
                setChoices({ ...choices, [albumId]: pid });
              },
            }}
          />
        </>
      )}
    </Dialog>
  );
}

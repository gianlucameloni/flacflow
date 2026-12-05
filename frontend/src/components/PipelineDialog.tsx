import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { ApiError, api } from "../api/client";
import type { PipelineRequest } from "../api/types";
import { DiffView } from "./DiffView";

interface Props {
  /** null = closed */
  request: PipelineRequest | null;
  title?: string;
  onClose: () => void;
}

/** Preview of "Esegui pipeline": diff grouped by album/track + warnings, then Applica. */
export function PipelineDialog({ request, title, onClose }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const qc = useQueryClient();
  const open = request !== null;
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  const preview = useQuery({
    queryKey: ["pipeline-preview", request],
    queryFn: () => api.previewPipeline(request as PipelineRequest),
    enabled: open,
    staleTime: 0,
    gcTime: 0,
  });
  const apply = useMutation({
    mutationFn: () => api.applyPipeline({ ...(request as PipelineRequest), token: preview.data!.token }),
    onSuccess: () => {
      void qc.invalidateQueries();
      onClose();
    },
  });
  const stale = apply.error instanceof ApiError && apply.error.status === 409;
  const data = preview.data;

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      className="m-auto max-h-[88vh] w-full max-w-4xl flex-col rounded-lg border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/40 open:flex dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
    >
      <div className="border-b border-zinc-200 px-5 py-3 dark:border-zinc-700">
        <h2 className="text-lg font-semibold">{title ?? "Esegui pipeline"}</h2>
        {data && (
          <p className="text-sm text-zinc-500">
            {data.changed_tracks} tracce da modificare in {data.albums.length} album · {data.warning_count} avvisi
          </p>
        )}
      </div>
      <div className="min-h-[120px] flex-1 overflow-auto px-5 py-4">
        {preview.isLoading && <p className="text-sm text-zinc-500">Calcolo dell'anteprima…</p>}
        {preview.error && <p className="text-sm text-red-600">{preview.error.message}</p>}
        {data && <DiffView albums={data.albums} />}
      </div>
      <div className="flex items-center gap-2 border-t border-zinc-200 px-5 py-3 dark:border-zinc-700">
        {apply.error && (
          <p className="mr-auto text-sm text-red-600">
            {apply.error.message}{" "}
            {stale && (
              <button
                className="underline"
                onClick={() => {
                  apply.reset();
                  void preview.refetch();
                }}
              >
                Rigenera anteprima
              </button>
            )}
          </p>
        )}
        <button className="btn ml-auto" onClick={onClose}>
          Chiudi
        </button>
        <button
          className="btn btn-primary"
          disabled={!data || data.changed_tracks === 0 || apply.isPending || preview.isFetching}
          onClick={() => apply.mutate()}
        >
          Applica
        </button>
      </div>
    </dialog>
  );
}

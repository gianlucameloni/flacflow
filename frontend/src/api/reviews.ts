import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, request, type ExportPlanInput } from "./client";
import { useT } from "../i18n";

export const reviewLabels = {
  library: "inspection.open",
  audit: "exportAudit.title",
  conflicts: "export.analyzeConflicts",
  player: "tools.playerCopyPreview",
  export: "norm.previewDest",
  cleanup: "common.cleanup",
} as const;

export interface Review {
  id: string;
  kind: keyof typeof reviewLabels;
  status: "running" | "done" | "error" | "stopped";
  workspace: number | null;
  done: number;
  total: number;
  started: number;
  key?: string;
  run?: number;
  include_unverified?: boolean;
  inputs?: ExportPlanInput;
}

declare module "@tanstack/react-router" {
  interface HistoryState {
    sharedReview?: Review;
  }
}

export function useReviews(details = false) {
  const recent = useQuery({
    queryKey: ["reviews", details],
    queryFn: () => request<Review[]>(details ? "api/reviews?details=true" : "api/reviews"),
    refetchInterval: q => q.state.data?.some(r => r.status === "running") ? 1500 : 60000,
    refetchOnMount: "always",
    refetchOnWindowFocus: "always",
  });
  return { recent, stop: useStopCheck() };
}

function useStopCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => request<unknown>("api/reviews/" + id + "/stop", { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({queryKey: ["reviews"]}),
  });
}

type Page<Row, Context> = Review & { rows: Row[]; context: Context; more: boolean };

export function useReport<Row, Context = unknown>(id?: string) {
  const qc = useQueryClient();
  const queryKey = ["review", id];
  return useQuery({
    queryKey,
    enabled: !!id,
    queryFn: async ({ signal }): Promise<Page<Row, Context>> => {
      const previous = qc.getQueryData<Page<Row, Context>>(queryKey);
      let offset = previous?.rows.length ?? 0;
      const added: Row[] = [];
      let context = previous?.context;
      let page: Page<Row, Context>;
      do {
        page = await request<Page<Row, Context>>(`api/reviews/${id}?offset=${offset}`, { signal });
        context ??= page.context;
        added.push(...page.rows);
        offset += page.rows.length;
      } while (page.more);
      return { ...page, context, rows: [...(previous?.rows ?? []), ...added] };
    },
    refetchInterval: q => q.state.error instanceof ApiError && q.state.error.status === 404
      ? false : q.state.data?.status === "running" || q.state.error ? 1200 : false,
    refetchOnWindowFocus: "always",
    gcTime: 30000,
  });
}

export function useCheck<Row, Context = unknown>(url: string, input?: unknown, shared?: string) {
  const t = useT();
  const qc = useQueryClient();
  const [id, setId] = useState(shared);
  const stop = useStopCheck();
  const launch = useMutation({
    mutationFn: () => request<Review>(url, { method: "POST", body: JSON.stringify(input) }),
    onSuccess: job => {
      setId(job.id);
      void qc.invalidateQueries({ queryKey: ["reviews"] });
    },
  });
  const report = useReport<Row, Context>(id);
  const data = report.error ? undefined : report.data;
  const running = launch.isPending || (!!id && report.isPending) || data?.status === "running";
  const error = launch.error?.message ?? report.error?.message ?? stop.error?.message ??
    (data?.status === "error" ? t("export.analysisIncomplete") : data?.status === "stopped" ? t("reviews.stopped") : "");
  return { data, running, error, rows: data?.rows ?? [], start: () => { setId(undefined); launch.mutate(); },
    stop: id ? () => stop.mutate(id) : undefined };
}

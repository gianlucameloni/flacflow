import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { refreshAfterHistory } from "../api/historyQueue";
import type { IntlImportPreview } from "../api/types";
import { applyHistoryResult, toastUndoable } from "../hooks/useHistory";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";

const reasons = {
  missing: "intlImport.missing",
  multiple: "intlImport.multiple",
  combined: "intlImport.combined",
  conflict: "intlImport.conflict",
  edited: "intlImport.edited",
  cue: "intlImport.cue",
} as const;

function TagValues({ tag, values }: { tag: string; values: string[] }) {
  const t = useT();
  return (
    <div>
      <dt className="font-mono text-xs text-zinc-500 dark:text-zinc-400">{tag}</dt>
      <dd className="break-words">{values.length ? values.join(" · ") : t("common.none")}</dd>
    </div>
  );
}

function ImportRow({ row }: { row: IntlImportPreview["rows"][number] }) {
  const t = useT();
  return (
    <tr className="border-t border-zinc-200 align-top dark:border-zinc-700" data-testid="intl-import-row">
      <th scope="row" className="break-all px-3 py-2 font-normal">
        <code className="font-semibold">{row.tag}</code>
        <div className="text-xs text-zinc-500 dark:text-zinc-400">{row.rel_path}</div>
      </th>
      <td className="px-3 py-2">
        <dl className="space-y-1">
          <TagValues tag={row.tag} values={row.primary} />
          <TagValues tag={`${row.tag}_ORIGINAL`} values={row.original} />
          {row.international.length > 0 && <TagValues tag={`${row.tag}_INTL`} values={row.international} />}
        </dl>
      </td>
      <td className="px-3 py-2">
        {row.reason ? (
          <p className="text-amber-800 dark:text-amber-300">{t(reasons[row.reason])}</p>
        ) : (
          <dl className="space-y-1">
            <TagValues tag={row.tag} values={row.original} />
            {row.restored_intl.length > 0 && <TagValues tag={`${row.tag}_INTL`} values={row.restored_intl} />}
          </dl>
        )}
      </td>
    </tr>
  );
}

export function IntlImportReview({ workspaceId, createdAt, status }: {
  workspaceId: number;
  createdAt?: string;
  status: "pending" | "skipped";
}) {
  const t = useT();
  const qc = useQueryClient();
  const prompt = `${workspaceId}:${createdAt ?? ""}`;
  const [lastPrompt, savePrompt] = usePersistentState<string | null>("flacflow.intlImportPrompt", null);
  const [open, setOpen] = useState(status === "pending" && lastPrompt !== prompt);
  useEffect(() => {
    if (open && status === "pending" && lastPrompt !== prompt) savePrompt(prompt);
  }, [open, status, lastPrompt, prompt, savePrompt]);
  const [offset, setOffset] = useState(0);
  const preview = useQuery({
    queryKey: ["intl-import", workspaceId, status, offset],
    queryFn: () => api.previewIntlImport(workspaceId, offset),
    enabled: open,
    retry: false,
  });
  const choice = useMutation({
    mutationFn: (action: "restore" | "keep") => api.resolveIntlImport(workspaceId, action, preview.data?.token),
    onSuccess: (result) => {
      applyHistoryResult(qc, result);
      if (result.changeset) toastUndoable(qc, result, t("intlImport.restored"));
      refreshAfterHistory(qc, true);
    },
    onError: () => {
      void qc.invalidateQueries({ queryKey: ["intl-import", workspaceId] });
      void qc.invalidateQueries({ queryKey: ["workspace"] });
    },
  });
  const data = preview.data;
  const total = data ? data.restorable + data.skipped : 0;
  return (
    <>
      <Alert tone={status === "skipped" ? "warn" : "info"} data-testid="intl-import-notice">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>{t(status === "pending" ? "intlImport.prompt" : "intlImport.autoSkipped")}</span>
          <Button size="sm" onClick={() => setOpen(true)}>{t("intlImport.review")}</Button>
        </div>
      </Alert>
      <Dialog open={open} onClose={() => setOpen(false)} busy={choice.isPending} size="lg" title={t("intlImport.title")}
        testId="intl-import-dialog"
        footer={(
          <>
            <Button variant="ghost" onClick={() => setOpen(false)} disabled={choice.isPending}>{t("common.close")}</Button>
            <Button onClick={() => choice.mutate("keep")} disabled={choice.isPending} data-testid="intl-import-keep">
              {t(status === "pending" ? "intlImport.keep" : "intlImport.dismiss")}
            </Button>
            {status === "pending" && (
              <Button variant="primary" disabled={!data?.restorable || preview.isFetching || choice.isPending}
                onClick={() => choice.mutate("restore")} data-testid="intl-import-restore">
                {t("intlImport.restore")}
              </Button>
            )}
          </>
        )}>
        <p className="text-sm">{t("intlImport.overlayHelp")}</p>
        {preview.isFetching && <p className="flex items-center gap-2 text-sm"><Spinner /> {t("common.loading")}</p>}
        {(choice.error || preview.error) && <Alert tone="error">{(choice.error ?? preview.error)?.message}</Alert>}
        {data && (
          <>
            <p className="text-sm" data-testid="intl-import-counts">{t("intlImport.counts", { n: data.restorable, skipped: data.skipped })}</p>
            {total > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full table-fixed text-left text-sm">
                  <thead>
                    <tr>
                      <th scope="col" className="w-1/4 px-3 py-2">{t("intlImport.field")}</th>
                      <th scope="col" className="px-3 py-2">{t("intlImport.before")}</th>
                      <th scope="col" className="px-3 py-2">{t("intlImport.after")}</th>
                    </tr>
                  </thead>
                  <tbody>{data.rows.map((row) => <ImportRow key={`${row.track_id}:${row.tag}`} row={row} />)}</tbody>
                </table>
              </div>
            )}
            {total > data.page_size && (
              <div className="flex justify-end gap-2">
                <Button size="sm" disabled={!offset} onClick={() => setOffset(offset - data.page_size)}>{t("intlImport.previous")}</Button>
                <Button size="sm" disabled={offset + data.page_size >= total} onClick={() => setOffset(offset + data.page_size)}>{t("intlImport.next")}</Button>
              </div>
            )}
          </>
        )}
      </Dialog>
    </>
  );
}

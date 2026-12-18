import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function LibraryActivity() {
  const t = useT();
  const qc = useQueryClient();
  const [batch, select] = useState("");
  const recent = useQuery({ queryKey: ["export-history", "activity"], queryFn: api.activities });
  const plan = useQuery({ queryKey: ["export-history", "activity", batch], queryFn: () => api.activityPlan(batch), enabled: !!batch, retry: false });
  const undo = useMutation({
    mutationFn: (token: string) => api.reverseActivity(batch, token),
    onSuccess: () => { select(""); void qc.invalidateQueries(); },
    onError: () => void plan.refetch(),
  });
  const label = (v: string) => t(v === "blocked" ? "activity.blocked" : v === "undone" ? "activity.undone" :
    v === "failed" ? "activity.failed" : v === "ready" ? "activity.ready" : v === "done" ? "activity.done" :
    v === "partial" ? "activity.partial" : "activity.check");
  return <section className="card space-y-3 p-4" data-testid="library-activity">
    <h2 className="font-semibold">{t("activity.title")}</h2>
    <p className="text-sm">{t("activity.hint")}</p>
    {recent.error && <Alert tone="error">{recent.error.message}</Alert>}
    {undo.isSuccess && <Alert tone="info">{t("activity.undone")}</Alert>}
    <div className="max-h-64 divide-y overflow-auto">
      {recent.data?.map(item => <div key={item.batch} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
        <span>{new Date(item.created).toLocaleString()} · {t(item.batch.startsWith("move-") ? "activity.move" : "activity.export")} · {t("activity.files", { n: item.count })} · {label(item.status)}</span>
        <Button size="sm" onClick={() => { undo.reset(); select(item.batch); }}>{t("activity.review")}</Button>
      </div>)}
    </div>
    <Dialog open={!!batch} busy={undo.isPending} title={t("activity.review")} onClose={() => select("")}
      footer={<Button variant="primary" disabled={!plan.data?.ready || plan.isFetching || undo.isPending}
        onClick={() => plan.data && undo.mutate(plan.data.token)}>{t("activity.confirm")}</Button>}>
      {(plan.error || undo.error) && <Alert tone="error">{(plan.error ?? undo.error)?.message}</Alert>}
      {plan.isFetching && <p>{t("common.loading")}</p>}
      <div className="divide-y text-sm">
        {plan.data?.files.map(file => <div key={file.id} className="space-y-1 break-all py-2">
          <strong>{label(file.state)}</strong>
          <div>{file.path}</div>
          <div>→ {file.previous || t("activity.quarantine")}</div>
        </div>)}
      </div>
    </Dialog>
  </section>;
}

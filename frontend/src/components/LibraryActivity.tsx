import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { QueryState, Loading } from "./ui/QueryState";

export function LibraryActivity() {
  const t = useT();
  const qc = useQueryClient();
  const [batch, select] = useState("");
  const days = useQuery({ queryKey: ["activity-days"], queryFn: api.retentionDays });
  const [retention, setRetention] = useState<number>();
  const save = useMutation({ mutationFn: api.saveRetentionDays, onSuccess: value => {
    qc.setQueryData(["activity-days"], value); setRetention(undefined);
  } });
  const recent = useQuery({ queryKey: ["export-history", "activity"], queryFn: api.activities });
  const plan = useQuery({ queryKey: ["export-history", "activity", batch], queryFn: () => api.activityPlan(batch), enabled: !!batch, retry: false });
  const undo = useMutation({
    mutationFn: (token: string) => api.reverseActivity(batch, token),
    onSuccess: () => { select(""); void qc.invalidateQueries(); },
    onError: () => void plan.refetch(),
  });
  const label = (v: string) => t(v === "expired" ? "replace.expired" : v === "blocked" ? "activity.blocked" : v === "undone" ? "activity.undone" :
    v === "failed" ? "activity.failed" : v === "ready" ? "activity.ready" : v === "done" ? "activity.done" :
    v === "partial" ? "activity.partial" : "activity.check");
  return <section className="card space-y-3 p-4" data-testid="library-activity">
    <h2 className="font-semibold">{t("activity.title")}</h2>
    <p className="text-sm">{t("activity.hint")}</p>
    <form className="flex flex-wrap items-center gap-2 text-sm" onSubmit={e => {
      e.preventDefault();
      if (retention) save.mutate(retention);
    }}>
      <label>{t("replace.days")} <input type="number" className="input w-24" min={1} max={365} value={retention ?? days.data ?? ""}
        onChange={e => setRetention(Number(e.target.value))} /></label>
      <Button type="submit" disabled={!retention || save.isPending}>{t("common.save")}</Button>
      {save.error && <Alert tone="error">{save.error.message}</Alert>}
    </form>
    {(recent.error || days.error) && <QueryState of={[recent, days]} />}
    {undo.isSuccess && <Alert tone="info">{t("activity.undone")}</Alert>}
    <div className="max-h-64 divide-y overflow-auto">
      {recent.data?.map(item => <div key={item.batch} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
        <span>{new Date(item.created).toLocaleString()} · {t(item.batch.startsWith("move-") ? "activity.move" : item.batch.startsWith("tags-") ? "replace.tags" : item.batch.startsWith("replace-") ? "replace.title" : item.batch.startsWith("add-") ? "complete.title" : "activity.export")} · {t("activity.files", { n: item.count })} · {label(item.status)}<span className="block break-all text-xs text-zinc-500 dark:text-zinc-400">{item.folder}</span></span>
        <Button size="sm" onClick={() => { undo.reset(); select(item.batch); }}>{t("activity.review")}</Button>
      </div>)}
    </div>
    <Dialog open={!!batch} busy={undo.isPending} title={t("activity.review")} onClose={() => select("")}
      footer={<Button variant="primary" disabled={!plan.data?.ready || plan.isFetching || undo.isPending}
        onClick={() => plan.data && undo.mutate(plan.data.token)}>{t("activity.confirm")}</Button>}>
      {(plan.error || undo.error) && <Alert tone="error">{(plan.error ?? undo.error)?.message}</Alert>}
      {plan.isFetching && <Loading />}
      {!!plan.data?.references.length && <Alert tone="warn">
        {t("activity.links")}
        {plan.data.references.map(path => <p key={path} className="break-all font-mono text-xs">{path}</p>)}
      </Alert>}
      <div className="divide-y text-sm">
        {plan.data?.files.map(file => <div key={file.id} className="space-y-1 break-all py-2">
          <strong>{label(file.state)}</strong>
          {file.expires && <p>{t("replace.expires", { date: new Date(file.expires).toLocaleString() })}</p>}
          <div>{file.path}</div>
          <div>→ {file.previous || t("activity.quarantine")}</div>
        </div>)}
      </div>
    </Dialog>
  </section>;
}

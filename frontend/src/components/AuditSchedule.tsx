import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { fmtDateTime, useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

export function AuditSchedule({ path, duplicates }: { path: string; duplicates: boolean }) {
  const t = useT();
  const client = useQueryClient();
  const [days, setDays] = useState(7);
  const queryKey = ["folder-check-schedule"];
  const query = useQuery({ queryKey, queryFn: api.auditSchedule, refetchInterval: 60_000 });
  const save = useMutation({
    mutationFn: (interval: number) => api.setAuditSchedule({ days: interval, path, duplicates }),
    onSuccess: (data) => client.setQueryData(queryKey, data),
  });
  const plan = query.data;
  const last = plan?.last;
  const error = query.error ?? save.error;
  return (
    <details className="card space-y-3 p-4 text-sm" open={!!plan?.days || undefined}>
      <summary className="cursor-pointer font-semibold">{t("audit.title")}</summary>
      <p>{t("audit.help")}</p>
      {error && <Alert tone="error">{error.message}</Alert>}
      {plan && plan.days !== 0 && (
        <div className="space-y-1">
          <p className="break-all font-mono">{plan.path}</p>
          <p>{t(plan.days === 1 ? "audit.daily" : "audit.weekly")} · {t("audit.next", { time: fmtDateTime(plan.due) })}</p>
          {plan.duplicates && <p>{t("tools.findDuplicates")}</p>}
          {last && (
            <p role="status">
              {fmtDateTime(last.time)} · {last.status === "done" ? t("audit.result", {
                files: last.files, errors: last.errors, warnings: last.warnings,
              }) : t(`audit.${last.status}`)}
            </p>
          )}
          <Button disabled={save.isPending} onClick={() => save.mutate(0)}>{t("audit.disable")}</Button>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <select className="select !w-auto" aria-label={t("audit.title")} value={days}
          onChange={e => setDays(Number(e.target.value))}>
          <option value="1">{t("audit.daily")}</option>
          <option value="7">{t("audit.weekly")}</option>
        </select>
        <Button disabled={!path || !plan || save.isPending} onClick={() => save.mutate(days)}>
          {t(plan?.days ? "audit.replace" : "audit.save")}
        </Button>
      </div>
    </details>
  );
}

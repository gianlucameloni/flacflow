import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import { destLabel, type Destination } from "../api/types";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

export function ExportRecovery({ runId, onStarted }: { runId: number; onStarted: (id: number) => void }) {
  const t = useT();
  const review = useMutation({ mutationFn: () => api.recoveryPreview(runId) });
  const start = useMutation({ mutationFn: api.startExport, onSuccess: (run) => onStarted(run.id) });
  const result = review.data;
  const error = start.error ?? review.error;
  return <section className="space-y-2 rounded-control border p-3">
    <Button size="sm" disabled={review.isPending || start.isPending} onClick={() => { start.reset(); review.mutate(); }}>
      {review.isPending ? t("common.loading") : t("export.reviewRecovery")}
    </Button>
    {error && <p role="alert">{error.message}</p>}
    {result && <div>
      <p>{t("export.recoveryConfirmed", { n: result.confirmed })}</p>
      {Object.entries(result.missing).map(([dest, n]) => <p key={dest}>{destLabel(dest as Destination)} · {t("export.recoveryMissing", { n })}</p>)}
      {result.conflicts.length > 0 && <details open>
        <summary>{t("export.recoveryConflicts", { n: result.conflicts.length })}</summary>
        <ul className="max-h-40 overflow-auto">{result.conflicts.map(row =>
          <li key={row.destination + row.path}>{row.destination} / {row.path}</li>)}</ul>
      </details>}
      {Object.keys(result.missing).length === 0 && <p>{t("export.recoveryNoMissing")}</p>}
      {result.conflicts.length === 0 && Object.keys(result.missing).length > 0 &&
        <Button size="sm" disabled={start.isPending} onClick={() => start.mutate(result.request)}>{t("export.recoverMissing")}</Button>}
    </div>}
  </section>;
}

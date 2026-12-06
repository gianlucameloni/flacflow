import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, Square } from "lucide-react";
import { api } from "../api/client";
import { useIntegrityCheck, useIntegrityState } from "../hooks/useIntegrity";
import { Button } from "./ui/Button";

/** A job progress bar with an Interrompi button (shared by the integrity and analysis jobs). */
export function JobProgress({
  label,
  done,
  total,
  onCancel,
  cancelling,
  testId,
}: {
  label: string;
  done: number;
  total: number;
  onCancel: () => void;
  cancelling?: boolean;
  testId: string;
}) {
  const pct = total ? Math.round((done / total) * 100) : 0;
  return (
    <div className="card flex items-center gap-3 px-3 py-2 text-sm" data-testid={testId}>
      <span className="whitespace-nowrap">
        {label}: {done}/{total}
      </span>
      <div className="h-2 w-40 overflow-hidden rounded bg-zinc-200 dark:bg-zinc-800" role="progressbar" aria-label={label} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full bg-indigo-600 transition-all" style={{ width: `${pct}%` }} />
      </div>
      <Button size="sm" icon={Square} onClick={onCancel} disabled={cancelling} title="Interrompe il lavoro in corso: i risultati già calcolati restano">
        Interrompi
      </Button>
    </div>
  );
}

/** Live progress of the integrity job (hidden when idle). */
export function IntegrityProgress() {
  const st = useIntegrityState();
  const qc = useQueryClient();
  const cancel = useMutation({
    mutationFn: api.integrityCancel,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["integrity"] }),
  });
  const d = st.data;
  if (!d || !d.running) return null;
  return (
    <JobProgress label="Verifica integrità" done={d.done} total={d.total} onCancel={() => cancel.mutate()} cancelling={cancel.isPending} testId="integrity-progress" />
  );
}

/** "Avvia verifica integrità" button: the selection when there is one, else the scope given by the caller. */
export function IntegrityButton({
  label = "Avvia verifica integrità",
  request,
  title,
}: {
  label?: string;
  request: { all?: boolean; album_ids?: number[]; track_ids?: number[] };
  title?: string;
}) {
  const check = useIntegrityCheck();
  return (
    <Button icon={ShieldCheck} data-testid="integrity-check" disabled={check.isPending} title={title} onClick={() => check.mutate(request)}>
      {label}
    </Button>
  );
}

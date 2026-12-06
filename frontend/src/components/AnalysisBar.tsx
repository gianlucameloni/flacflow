import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { useAnalysisRun, useAnalysisState } from "../hooks/useAnalysis";
import { JobProgress } from "./IntegrityBar";

/** Live progress of the spectral analysis job (hidden when idle). */
export function AnalysisProgress() {
  const st = useAnalysisState();
  const qc = useQueryClient();
  const cancel = useMutation({
    mutationFn: api.analysisCancel,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["analysis"] }),
  });
  const d = st.data;
  if (!d || !d.running) return null;
  return (
    <JobProgress label="Analisi spettrale" done={d.done} total={d.total} onCancel={() => cancel.mutate()} cancelling={cancel.isPending} testId="analysis-progress" />
  );
}

/** "Analizza" button: spectral analysis of the given tracks / albums / the whole workspace. */
export function AnalysisButton({
  label = "Analizza",
  request,
}: {
  label?: string;
  request: { all?: boolean; album_ids?: number[]; track_ids?: number[] };
}) {
  const run = useAnalysisRun();
  return (
    <button
      className="btn"
      data-testid="analysis-run"
      disabled={run.isPending}
      title="Taglio in frequenza, bit effettivi e autenticità hi-res (euristica, solo lettura)"
      onClick={() => run.mutate(request)}
    >
      {label}
    </button>
  );
}

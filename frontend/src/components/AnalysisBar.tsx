import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AudioLines } from "lucide-react";
import { api } from "../api/client";
import { useAnalysisRun, useAnalysisState } from "../hooks/useAnalysis";
import { JobProgress } from "./IntegrityBar";
import { Button } from "./ui/Button";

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

/** "Avvia analisi" button: spectral analysis of the given tracks / albums / the whole workspace. */
export function AnalysisButton({
  label = "Avvia analisi",
  request,
}: {
  label?: string;
  request: { all?: boolean; album_ids?: number[]; track_ids?: number[] };
}) {
  const run = useAnalysisRun();
  return (
    <Button
      icon={AudioLines}
      data-testid="analysis-run"
      disabled={run.isPending}
      title="Taglio in frequenza, bit effettivi e autenticità hi-res (euristica, solo lettura)"
      onClick={() => run.mutate(request)}
    >
      {label}
    </Button>
  );
}

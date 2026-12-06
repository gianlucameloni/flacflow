import { AudioLines } from "lucide-react";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { Button } from "./ui/Button";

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

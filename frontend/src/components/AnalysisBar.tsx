import { AudioLines } from "lucide-react";
import { useAnalysisRun } from "../hooks/useAnalysis";
import { Button } from "./ui/Button";
import { useT } from "../i18n";

/** "Avvia analisi" button: spectral analysis of the given tracks / albums / the whole workspace. */
export function AnalysisButton({
  label,
  request,
}: {
  label?: string;
  request: { all?: boolean; album_ids?: number[]; track_ids?: number[] };
}) {
  const t = useT();
  const run = useAnalysisRun();
  return (
    <Button
      icon={AudioLines}
      data-testid="analysis-run"
      disabled={run.isPending}
      title={t("common.cutoffFrequencyEffective")}
      onClick={() => run.mutate(request)}
    >
      {label ?? t("common.startAnalysis")}
    </Button>
  );
}

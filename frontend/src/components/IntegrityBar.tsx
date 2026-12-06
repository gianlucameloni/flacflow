import { ShieldCheck } from "lucide-react";
import { useIntegrityCheck } from "../hooks/useIntegrity";
import { Button } from "./ui/Button";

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

import { ShieldCheck } from "lucide-react";
import { useIntegrityCheck } from "../hooks/useIntegrity";
import { Button } from "./ui/Button";
import { useT } from "../i18n";

/** "Avvia verifica integrità" button: the selection when there is one, else the scope given by the caller. */
export function IntegrityButton({
  label,
  request,
  title,
}: {
  label?: string;
  request: { all?: boolean; album_ids?: number[]; track_ids?: number[] };
  title?: string;
}) {
  const t = useT();
  const check = useIntegrityCheck();
  return (
    <Button icon={ShieldCheck} data-testid="integrity-check" disabled={check.isPending} title={title} onClick={() => check.mutate(request)}>
      {label ?? t("common.startIntegrityCheck")}
    </Button>
  );
}

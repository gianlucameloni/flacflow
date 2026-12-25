import { RotateCcw } from "lucide-react";
import { useT } from "../../i18n";
import { Button } from "./Button";

/** Puts a setting back to its default. It follows the field on the same line. */
export function ResetButton({ onClick, disabled, testId }: { onClick: () => void; disabled?: boolean; testId?: string }) {
  const t = useT();
  return <Button icon={RotateCcw} title={t("settings.restoreDefault")} onClick={onClick} disabled={disabled} data-testid={testId} className="shrink-0">
    {t("common.reset")}
  </Button>;
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { api } from "../api/client";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { ruleTypeLabel } from "../lib";
import { useT } from "../i18n";

/**
 * One-time offer of rule types added after the installation (DESIGN 17.5): "Add to the Common pipeline" puts
 * them in, "Dismiss" hides the card for good (the app remembers it). Nothing is added by itself.
 */
export function RuleSuggestionCard({ types }: { types: string[] }) {
  const t = useT();
  const qc = useQueryClient();
  const info = useQuery({ queryKey: ["rule-types"], queryFn: api.ruleTypes, staleTime: Infinity });
  const done = () => void qc.invalidateQueries({ queryKey: ["providers"] });
  const add = useMutation({
    meta: { inline: true },
    mutationFn: api.addRuleSuggestion,
    onSuccess: () => {
      done();
      toast(t("settings.newRulesAdded"));
    },
  });
  const dismiss = useMutation({ meta: { inline: true }, mutationFn: api.dismissRuleSuggestion, onSuccess: done });
  if (types.length === 0) return null;
  const names = types
    .map((ty) => {
      const i = info.data?.find((x) => x.type === ty);
      return i ? ruleTypeLabel(i) : ty;
    })
    .sort()
    .join(", ");
  const busy = add.isPending || dismiss.isPending;
  return (
    <Alert tone="info" data-testid="rule-suggestion">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-0 flex-1">
          <div className="font-medium">{t("settings.newRulesAvailable", { names })}</div>
          <div className="text-xs">{t("settings.newRulesHelp")}</div>
        </div>
        <Button size="sm" variant="primary" icon={Plus} disabled={busy} onClick={() => add.mutate()} data-testid="rule-suggestion-add">
          {t("settings.addToCommon")}
        </Button>
        <Button size="sm" icon={X} disabled={busy} onClick={() => dismiss.mutate()} data-testid="rule-suggestion-dismiss">
          {t("settings.dismiss")}
        </Button>
      </div>
      {(add.error || dismiss.error) && <p className="mt-1 text-xs text-red-700 dark:text-red-400">{(add.error ?? dismiss.error)?.message}</p>}
    </Alert>
  );
}

import { destLabel, type ExportPlan } from "../api/types";
import { useT } from "../i18n";
import { fmtSize } from "../lib";

export function ExportSpace({ plan, policy }: { plan: ExportPlan; policy: "skip" | "overwrite" }) {
  const t = useT();
  if (!plan.space) return null;
  return <details className="text-sm" data-testid="export-space"><summary className="cursor-pointer font-medium">{t("export.spaceTitle")}</summary>
    <div className="space-y-2 py-2">{plan.destinations.map(dest => {
      const row = plan.space?.[dest];
      if (!row) return null;
      const amount = row[policy];
      const bytes = amount.exact_bytes + amount.estimated_bytes;
      return <div key={dest}>
        <strong>{destLabel(dest, plan.labels)}</strong> · {row.free_bytes == null ? t("export.freeUnknown") : t("export.freeBytes", { size: fmtSize(row.free_bytes) })}
        <p>{t(amount.estimated_files ? "export.writeEstimate" : "export.writeKnown", { size: fmtSize(bytes) })}
          {amount.unknown_files > 0 && ` · ${t("export.sizeUnknown", { n: amount.unknown_files })}`}</p>
      </div>;
    })}</div>
  </details>;
}

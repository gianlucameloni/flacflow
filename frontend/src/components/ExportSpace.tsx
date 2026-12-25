import { destLabel, type ExportPlan } from "../api/types";
import { useT } from "../i18n";
import { fmtSize } from "../lib";
import { actions, type Policy, type PreviewSelection, type summarize } from "./exportPreviewModel";
import { Badge } from "./ui/Badge";
import { PathText } from "./ui/PathText";

interface Props {
  plan: ExportPlan;
  policy: Policy;
  groups: ReturnType<typeof summarize>["groups"];
  fresh: boolean;
  onShow: (selection: PreviewSelection) => void;
}

export function ExportSpace({ plan, policy, groups, fresh, onShow }: Props) {
  const t = useT();
  const ready = fresh && plan.ok;
  return (
    <section className="space-y-2 text-sm" data-testid="plan-bases">
      {fresh && !plan.ok && <p>{t("preview.conditional")}</p>}
      <ul className="divide-y divide-zinc-200 dark:divide-zinc-700">
        {plan.destinations.map((dest) => {
          const group = groups.get(dest);
          return (
            <li
              key={dest}
              className="grid gap-1 py-2 sm:grid-cols-[minmax(0,1fr)_minmax(min-content,auto)] sm:gap-4"
              data-testid={`preview-${dest}`}
            >
              <div>
                <Badge className="mr-2">{destLabel(dest, plan.labels)}</Badge>
                <span className="text-zinc-500 dark:text-zinc-400">{t("export.baseFolder")}</span>{" "}
                <PathText path={plan.bases[dest] ?? "—"} className="text-[0.8125rem]" />
              </div>
              <div className="space-y-1 sm:justify-self-end sm:text-right">
                {!group && ready && <p>{t("preview.noOutput")}</p>}
                {group &&
                  (["audio", "extras"] as const).map((category) => {
                    const counts = group[category];
                    const visible = actions.filter(
                      (a) => counts[a] && (ready || a === "blocked" || a === "unavailable"),
                    );
                    if (!visible.length) return null;
                    return (
                      <div key={category} className="flex flex-wrap items-baseline sm:justify-end gap-x-3 gap-y-1 tabular-nums">
                        <strong>{t(`preview.${category}`)}</strong>
                        {visible.map((a) => (
                          <button key={a} type="button" className="link text-left" disabled={!fresh}
                            aria-label={t("preview.show", { destination: destLabel(dest, plan.labels),
                              kind: t(`preview.${category}`), action: t(`preview.${a}`), n: counts[a]! })}
                            onClick={() => onShow({ destination: dest, category, action: a })}>
                            {t(`preview.${a}`)} {counts[a]}
                          </button>
                        ))}
                      </div>
                    );
                  })}
              </div>
            </li>
          );
        })}
      </ul>
      {ready && [...groups.values()].some(({ extras }) => extras.create || extras.replace) && (
        <p className="text-xs">
          {t("preview.dependent")} {!!plan.manifests?.length && t("preview.manifest")}
        </p>
      )}
      {ready && plan.space && (
        <details data-testid="export-space">
          <summary className="cursor-pointer font-medium">{t("export.spaceTitle")}</summary>
          <div className="space-y-2 py-2">
            {plan.destinations.map((dest) => {
              const row = plan.space?.[dest];
              if (!row) return null;
              const amount = row[policy];
              const bytes = amount.exact_bytes + amount.estimated_bytes;
              return (
                <div key={dest}>
                  <strong>{destLabel(dest, plan.labels)}</strong> ·{" "}
                  {row.free_bytes == null
                    ? t("export.freeUnknown")
                    : t("export.freeBytes", { size: fmtSize(row.free_bytes) })}
                  <p>
                    {bytes === 0 && amount.unknown_files > 0 ? (
                      t("preview.unknown", { n: amount.unknown_files })
                    ) : (
                      <>
                        {t(amount.estimated_files ? "export.writeEstimate" : "export.writeKnown", {
                          size: fmtSize(bytes),
                        })}
                        {amount.unknown_files > 0 && ` · ${t("export.sizeUnknown", { n: amount.unknown_files })}`}
                      </>
                    )}
                  </p>
                </div>
              );
            })}
          </div>
        </details>
      )}
    </section>
  );
}

import type { ReactNode } from "react";
import { useT } from "../../i18n";

export type ProgressTone = "info" | "ok" | "warn" | "error";

const BAR: Record<ProgressTone, string> = {
  info: "bg-indigo-600",
  ok: "bg-green-600",
  warn: "bg-amber-500",
  error: "bg-red-500",
};

/**
 * The one progress bar (jobs, export, compare). `total` 0 or undefined = indeterminate. Optional
 * `label` (left) and `detail` (right, e.g. "12/40 · ~2 min") render above the bar.
 */
export function Progress({
  done,
  total,
  tone,
  ariaLabel,
  label,
  detail,
  className = "",
  size = "md",
  testId,
}: {
  done: number;
  total?: number;
  tone?: ProgressTone;
  ariaLabel?: string;
  label?: ReactNode;
  detail?: ReactNode;
  className?: string;
  size?: "sm" | "md";
  testId?: string;
}) {
  const t = useT();
  const known = !!total && total > 0;
  const barTone = tone ?? (total && done >= total ? "ok" : "info");
  const pct = known ? Math.min(100, Math.round((done / (total as number)) * 100)) : 0;
  return (
    <div className={`min-w-0 ${className}`} data-testid={testId}>
      {(label || detail) && (
        <div className="mb-0.5 flex items-baseline justify-between gap-2 text-xs">
          <span className="truncate font-medium">{label}</span>
          <span className="shrink-0 tabular-nums text-zinc-500 dark:text-zinc-400">{detail}</span>
        </div>
      )}
      <div
        className={`overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800 ${size === "sm" ? "h-1.5" : "h-2"}`}
        role="progressbar"
        aria-label={ariaLabel ?? (typeof label === "string" ? label : t("common.progress"))}
        aria-valuenow={known ? pct : undefined}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className={`h-full rounded-full transition-all ${BAR[barTone]} ${known ? "" : "w-1/3 animate-pulse"}`} style={known ? { width: `${pct}%` } : undefined} />
      </div>
    </div>
  );
}

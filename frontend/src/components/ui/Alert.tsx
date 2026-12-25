import { AlertTriangle, Info, X, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";

export type AlertTone = "info" | "warn" | "error";

const STYLE: Record<AlertTone, { box: string; icon: typeof Info }> = {
  info: { box: "border-sky-300 bg-sky-50 text-sky-900 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-200", icon: Info },
  warn: { box: "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200", icon: AlertTriangle },
  error: { box: "border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950/40 dark:text-red-200", icon: XCircle },
};

/** Inline message box (validation errors, section errors, notes). */
export function Alert({ tone = "info", title, children, className = "", dismiss, ...rest }: {
  tone?: AlertTone;
  title?: ReactNode;
  children?: ReactNode;
  className?: string;
  dismiss?: { label: string; onClick: () => void };
} & Record<string, unknown>) {
  const { box, icon: Icon } = STYLE[tone];
  return (
    <div role={tone === "error" ? "alert" : "status"} className={`flex gap-2 rounded-(--radius-control) border p-3 text-sm ${box} ${className}`} {...rest}>
      <Icon size={16} aria-hidden className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1 wrap-anywhere">
        {title && <div className="font-semibold">{title}</div>}
        {children}
      </div>
      {dismiss && <Button icon={X} iconOnly size="sm" variant="ghost" className="shrink-0 self-start"
        label={dismiss.label} onClick={dismiss.onClick} />}
    </div>
  );
}

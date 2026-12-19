import type { ReactNode } from "react";

/** Numbered step of a flow (generalised from the Confronto page): circle with the number, title, body. */
export function Section({ step, title, subtitle, actions, children, className = "", testId }: { step?: number | string; title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; testId?: string }) {
  return (
    <section className={`card space-y-3 p-4 ${className}`} data-testid={testId}>
      <div className="flex items-center gap-2">
        {step !== undefined && (
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-xs font-semibold text-(--on-accent)" data-testid="section-number" aria-hidden>
            {step}
          </span>
        )}
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold">{title}</h2>
          {subtitle && <p className="text-xs text-zinc-500 dark:text-zinc-400">{subtitle}</p>}
        </div>
        {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

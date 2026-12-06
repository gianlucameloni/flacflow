import { type ReactNode, useId } from "react";

/** Labelled form field: label (text-xs font-medium), optional hint and error. Wraps the control in a <label>. */
export function Field({ label, children, hint, error, className = "" }: { label: ReactNode; children: ReactNode; hint?: ReactNode; error?: ReactNode; className?: string }) {
  const id = useId();
  return (
    <label className={`block ${className}`} aria-describedby={hint || error ? id : undefined}>
      <span className="mb-0.5 block text-xs font-medium text-zinc-700 dark:text-zinc-300">{label}</span>
      {children}
      {hint && !error && (
        <span id={id} className="mt-0.5 block text-xs text-zinc-500 dark:text-zinc-400">
          {hint}
        </span>
      )}
      {error && (
        <span id={id} className="mt-0.5 block text-xs text-red-700 dark:text-red-400">
          {error}
        </span>
      )}
    </label>
  );
}

import { cloneElement, isValidElement, type ReactNode, useId } from "react";

/** Labelled form field: label (text-xs font-medium), optional hint and error. Wraps the control in a <label>. */
export function Field({ label, children, action, hint, error, className = "" }: { label: ReactNode; children: ReactNode; /** button on the line of the control, such as ResetButton */ action?: ReactNode; hint?: ReactNode; error?: ReactNode; className?: string }) {
  const id = useId();
  const control = (hint || error) && isValidElement<{ "aria-describedby"?: string; "aria-invalid"?: boolean }>(children)
    ? cloneElement(children, {
        "aria-describedby": [children.props["aria-describedby"], id].filter(Boolean).join(" "),
        "aria-invalid": error ? true : children.props["aria-invalid"],
      })
    : children;
  return (
    <label className={`block ${className}`}>
      <span className="mb-0.5 block text-xs font-medium text-zinc-700 dark:text-zinc-300">{label}</span>
      {action ? <span className="flex items-center gap-2">{control}{action}</span> : control}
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

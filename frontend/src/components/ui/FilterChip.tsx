import type { ButtonHTMLAttributes, ReactNode } from "react";

/** Filter that is on or off, with an optional result count. For views and exclusive modes use Segmented. */
export function FilterChip({ active, count, children, className = "", ...rest }: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "type"> & { active: boolean; count?: ReactNode }) {
  return <button type="button" aria-pressed={active} className={`filter-chip ${className}`} {...rest}>
    <span>{children}</span>
    {count !== undefined && <span className="tabular-nums">{count}</span>}
  </button>;
}

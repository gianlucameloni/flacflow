import type { LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes } from "react";

/** Entry of a side menu. `current` marks the open section; leave it out when the entry opens a dialog. */
export function NavItem({ icon: Icon, current, children, className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; current?: boolean }) {
  return <button type="button" className={`nav-item ${className}`} aria-pressed={current} {...rest}>
    <Icon size={16} aria-hidden strokeWidth={2} className="shrink-0" />
    {children}
  </button>;
}

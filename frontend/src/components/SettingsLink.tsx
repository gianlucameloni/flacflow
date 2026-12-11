import { Link } from "@tanstack/react-router";
import { Settings } from "lucide-react";
import type { ReactNode } from "react";

type Search = { tab: string; section: string; provider?: string };

/**
 * Every pointer to the Settings: a link with the gear icon and an «Edit <what>» label, so it reads the same everywhere.
 * `button` draws it as a (small) button, `iconOnly` keeps just the gear (the label becomes the tooltip) for tight rows.
 */
export function SettingsLink({
  search,
  children,
  button,
  iconOnly,
  className = "",
  ...rest
}: {
  search: Search;
  children: ReactNode;
  button?: boolean;
  iconOnly?: boolean;
  className?: string;
  "data-testid"?: string;
}) {
  const label = typeof children === "string" ? children : undefined;
  const cls = button ? (iconOnly ? "btn btn-sm btn-icon" : "btn") : "link inline-flex items-center gap-1";
  return (
    <Link to="/settings" search={search} className={`${cls} ${className}`.trim()} title={label} aria-label={iconOnly ? label : undefined} {...rest}>
      <Settings size={button && !iconOnly ? 16 : 14} aria-hidden className="shrink-0" />
      {!iconOnly && children}
    </Link>
  );
}

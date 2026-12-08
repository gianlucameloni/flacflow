import { Link } from "@tanstack/react-router";
import { ChevronRight } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { useT } from "../../i18n";

export interface Crumb {
  label: string;
  /** router path; the last crumb (current page) has none */
  to?: string;
}

/** Page title (= nav label), one-line subtitle, optional breadcrumb and actions slot. */
export function PageHeader({ title, subtitle, actions, breadcrumb }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; breadcrumb?: Crumb[] }) {
  const t = useT();
  return (
    <div className="space-y-1">
      {breadcrumb && breadcrumb.length > 0 && (
        <nav aria-label={t("common.path")} className="flex flex-wrap items-center gap-1 text-xs text-zinc-500 dark:text-zinc-400">
          {breadcrumb.map((c, i) => (
            <Fragment key={i}>
              {i > 0 && <ChevronRight size={12} aria-hidden />}
              {c.to ? (
                <Link to={c.to} className="link">
                  {c.label}
                </Link>
              ) : (
                <span aria-current="page" className="truncate text-zinc-700 dark:text-zinc-300">
                  {c.label}
                </span>
              )}
            </Fragment>
          ))}
        </nav>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold">{title}</h1>
          {subtitle && <p className="text-sm text-zinc-500 dark:text-zinc-400">{subtitle}</p>}
        </div>
        {actions && <div className="ml-auto flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

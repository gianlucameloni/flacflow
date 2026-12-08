import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useRouterState } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useServerEvents } from "../api/events";
import { isHistoryRoute, useUndoShortcuts } from "../hooks/useHistory";
import { isTextEntry } from "../grid/tags";
import { JobsBar } from "./JobsBar";
import { PhaseIndicator } from "./PhaseIndicator";
import { PurchasesBell } from "./PurchasesBell";
import { ShortcutButton, ShortcutSheet } from "./ShortcutSheet";
import { Toaster } from "./Toast";
import { useT } from "../i18n";

const navItems = [
  { to: "/", label: "nav.workspace" },
  { to: "/export", label: "nav.export" },
  { to: "/compare", label: "nav.compare" },
  { to: "/tools", label: "nav.tools" },
  { to: "/settings", label: "nav.settings" },
] as const;

export function Layout() {
  const t = useT();
  useServerEvents();
  const path = useRouterState({ select: (s) => s.location.pathname });
  useUndoShortcuts(isHistoryRoute(path));
  const [sheet, setSheet] = useState(false);
  const version = useQuery({ queryKey: ["version"], queryFn: api.version, staleTime: Infinity });
  // "?" opens the shortcut sheet (never while typing or with another dialog open)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "?" || e.metaKey || e.ctrlKey || e.altKey) return;
      if (isTextEntry(e.target) || document.querySelector("dialog[open]")) return;
      e.preventDefault();
      setSheet(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-zinc-200 bg-white/90 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/90">
        <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-3 px-4 xl:gap-6">
          <div className="flex shrink-0 items-center gap-2 whitespace-nowrap text-lg font-semibold tracking-tight">
            <span className="inline-block h-6 w-6 rounded-md bg-indigo-600" aria-hidden />
            FlacFlow
            {version.data && (
              <span
                className="hidden whitespace-nowrap text-xs font-normal tabular-nums text-zinc-500 dark:text-zinc-400 xl:inline"
                title={t("common.flacflowVersion")}
              >
                v{version.data.version}
              </span>
            )}
          </div>
          <nav aria-label={t("common.main")} className="flex shrink-0 gap-0.5 xl:gap-1">
            {navItems.map((n) => (
              <Link
                key={n.to}
                to={n.to}
                activeOptions={{ exact: n.to === "/" ? false : true }}
                className="whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm font-medium text-zinc-600 xl:px-3 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
                activeProps={{
                  className:
                    "!bg-indigo-50 !text-indigo-700 dark:!bg-indigo-950 dark:!text-indigo-300",
                }}
              >
                {t(n.label)}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex min-w-0 items-center gap-1 xl:gap-3">
            <PhaseIndicator />
            <PurchasesBell />
            <ShortcutButton onClick={() => setSheet(true)} />
          </div>
        </div>
        <JobsBar />
      </header>
      <main className="mx-auto max-w-[1600px] px-4 pb-6 pt-9">
        <Outlet />
      </main>
      <ShortcutSheet open={sheet} onClose={() => setSheet(false)} />
      <Toaster />
    </div>
  );
}

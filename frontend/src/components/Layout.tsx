import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useRouterState } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useServerEvents } from "../api/events";
import { isHistoryRoute, useUndoShortcuts } from "../hooks/useHistory";
import { isTextEntry } from "../grid/tags";
import { JobsBar } from "./JobsBar";
import { PlayerBar, PlayerProvider } from "./Player";
import { useFlowStatus } from "../hooks/useFlowStatus";
import { PurchasesBell } from "./PurchasesBell";
import { ShortcutButton, ShortcutSheet } from "./ShortcutSheet";
import { Toaster } from "./Toast";
import { ToolsMenu } from "./ToolsMenu";
import { useT } from "../i18n";

const NAV_LINK =
  "inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm font-medium text-zinc-600 xl:px-3 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800";
const NAV_ACTIVE = "!bg-indigo-50 !text-indigo-700 dark:!bg-indigo-950 dark:!text-indigo-300";
const PILL = "rounded-full bg-zinc-200 px-1.5 text-[11px] font-semibold leading-4 tabular-nums text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200";

/** Small status badge inside a nav item: the number alone on narrow screens, the full label from lg up. */
function NavBadge({ short, long, tone = "neutral", testId }: { short: string; long?: string; tone?: "neutral" | "warn"; testId: string }) {
  const cls = tone === "warn" ? "rounded-full bg-amber-100 px-1.5 text-[11px] font-semibold leading-4 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200" : PILL;
  return (
    <span className={cls} data-testid={testId}>
      {long ? (
        <>
          <span className="lg:hidden">{short}</span>
          <span className="hidden lg:inline">{long}</span>
        </>
      ) : (
        short
      )}
    </span>
  );
}

export function Layout() {
  const t = useT();
  useServerEvents();
  const path = useRouterState({ select: (s) => s.location.pathname });
  useUndoShortcuts(isHistoryRoute(path));
  const flow = useFlowStatus();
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
    <PlayerProvider>
    <div className="min-h-screen">
      <a
        href="#main-content"
        className="sr-only z-50 rounded-md bg-white px-3 py-2 text-sm font-medium text-indigo-700 shadow focus:not-sr-only focus:fixed focus:left-4 focus:top-2 dark:bg-zinc-900 dark:text-indigo-300"
        data-testid="skip-link"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main-content")?.focus();
        }}
      >
        {t("common.skipToContent")}
      </a>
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
            <Link
              to="/"
              activeOptions={{ exact: false }}
              className={NAV_LINK}
              activeProps={{ className: NAV_ACTIVE }}
              title={flow.loaded ? `${t("count.album", { n: flow.albums })}${flow.modified ? ` · ${t("common.modifiedN", { n: flow.modified })}` : ""}. ${t("common.prepareTheTags")}` : t("common.prepareTheTags")}
            >
              {t("nav.workspace")}
              {flow.loaded && <NavBadge short={String(flow.albums)} testId="nav-badge-workspace" />}
            </Link>
            <Link
              to="/export"
              activeOptions={{ exact: false }}
              className={NAV_LINK}
              activeProps={{ className: NAV_ACTIVE }}
              title={
                flow.toClean
                  ? `${t("nav.cleanupPending")}. ${t("common.removeTheExported")}`
                  : flow.loaded
                    ? `${flow.todo === 0 && flow.exported > 0 ? t("common.exportedN", { n: flow.exported }) : t("common.toExportN", { n: flow.todo })}. ${t("common.writeTheAlbums")}`
                    : t("common.writeTheAlbums")
              }
            >
              {t("nav.export")}
              {flow.toClean ? (
                <NavBadge short="●" long={t("nav.cleanupPending")} tone="warn" testId="nav-badge-export" />
              ) : (
                flow.loaded && flow.todo > 0 && <NavBadge short={String(flow.todo)} long={t("common.toExportN", { n: flow.todo })} testId="nav-badge-export" />
              )}
            </Link>
            <ToolsMenu className={NAV_LINK} activeClassName={NAV_ACTIVE} />
            <Link to="/settings" activeOptions={{ exact: true }} className={NAV_LINK} activeProps={{ className: NAV_ACTIVE }}>
              {t("nav.settings")}
            </Link>
          </nav>
          <div className="ml-auto flex min-w-0 items-center gap-1 xl:gap-3">
            <PurchasesBell />
            <ShortcutButton onClick={() => setSheet(true)} />
          </div>
        </div>
        <JobsBar />
      </header>
      <main id="main-content" tabIndex={-1} className="mx-auto outline-none max-w-[1600px] px-4 pb-[calc(1.5rem+var(--player-h,0px))] pt-9">
        <Outlet />
      </main>
      <ShortcutSheet open={sheet} onClose={() => setSheet(false)} />
      <PlayerBar />
      <Toaster />
    </div>
    </PlayerProvider>
  );
}

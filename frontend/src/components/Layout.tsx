import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useRouterState } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useServerEvents } from "../api/events";
import { isHistoryRoute, useUndoShortcuts } from "../hooks/useHistory";
import { isTextEntry } from "../grid/tags";
import { CommandMenu } from "./CommandMenu";
import { WorkbenchCommandsProvider, WorkspaceCommandsProvider, type CommandAction } from "../hooks/useCommands";
import { JobsBar } from "./JobsBar";
import { PlayerBar, PlayerProvider } from "./Player";
import { useFlowStatus } from "../hooks/useFlowStatus";
import { anchorOf, Popover, type Anchor } from "./Popover";
import { Badge } from "./ui/Badge";
import { PurchasesBell } from "./PurchasesBell";
import { SHORTCUTS_EVENT, ShortcutButton, ShortcutSheet } from "./ShortcutSheet";
import { Toaster } from "./Toast";
import { ToolsMenu } from "./ToolsMenu";
import { useT } from "../i18n";
import { useTheme } from "../theme";

function DevelopmentBadge({ build }: { build: Awaited<ReturnType<typeof api.version>> }) {
  const t = useT();
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const title = [t("common.devBuild"), build.version, build.commit, build.build_date].filter(Boolean).join(" · ");
  return (
    <>
      <button
        type="button"
        title={title}
        aria-haspopup="dialog"
        aria-expanded={!!anchor}
        onClick={e => setAnchor(anchorOf(e.currentTarget))}
      >
        <Badge tone="warn">{t("common.devBadge")}</Badge>
      </button>
      {anchor && (
        <Popover anchor={anchor} role="dialog" label={t("common.devBuild")} onClose={() => setAnchor(null)} className="max-w-[95vw] p-3">
          <div className="font-semibold">{t("common.devBuild")}</div>
          <div className="break-all font-mono">{build.version}</div>
          {build.build_date && <time dateTime={build.build_date}>{build.build_date}</time>}
          {build.commit && /^[a-f0-9]{7,40}$/.test(build.commit) && (
            <a className="block break-all font-mono underline" href={`https://github.com/gianlucameloni/flacflow/commit/${build.commit}`} target="_blank" rel="noreferrer">
              {build.commit}
            </a>
          )}
        </Popover>
      )}
    </>
  );
}

const NAV_LINK =
  "ff-nav-link inline-flex items-center gap-1.5 whitespace-nowrap rounded-control px-2.5 py-1.5 text-sm font-medium text-zinc-600 xl:px-3 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800";
const NAV_ACTIVE = "ff-nav-active !bg-indigo-50 !text-indigo-700 dark:!bg-indigo-950 dark:!text-indigo-300";
const PILL = "rounded-full bg-zinc-200 px-1.5 text-caption font-semibold leading-4 tabular-nums text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200";

/** Small status badge inside a nav item: the number alone on narrow screens, the full label from lg up. */
function NavBadge({ short, long, tone = "neutral", testId }: { short: string; long?: string; tone?: "neutral" | "warn"; testId: string }) {
  const cls = tone === "warn" ? "rounded-full bg-amber-100 px-1.5 text-caption font-semibold leading-4 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200" : PILL;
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
  const disconnected = useServerEvents();
  const path = useRouterState({ select: (s) => s.location.pathname });
  useUndoShortcuts(isHistoryRoute(path));
  const flow = useFlowStatus();
  // one item for the whole work session: the workspace, an album and the export (DESIGN 18.4)
  const workspaceActive = path === "/" || path.startsWith("/album/") || path === "/export" || path === "/cleanup";
  const workspaceTitle = !flow.loaded
    ? t("common.prepareTheTags")
    : flow.workspacePath === "/cleanup"
      ? `${t("nav.cleanupPending")}. ${t("common.removeTheExported")}`
      : flow.toClean
        ? `${t("common.toExportN", { n: flow.todo })}. ${t("common.writeTheAlbums")}`
        : `${t("count.album", { n: flow.albums })}${flow.modified ? ` · ${t("common.modifiedN", { n: flow.modified })}` : ""}. ${t("common.prepareTheTags")}`;
  const [sheet, setSheet] = useState(false);
  const [workspaceCommands, setWorkspaceCommands] = useState<CommandAction[]>([]);
  const [workbenchCommands, setWorkbenchCommands] = useState<CommandAction[]>([]);
  const version = useQuery({ queryKey: ["version"], queryFn: api.version, staleTime: Infinity });
  // "?" opens the shortcut sheet (never while typing or with another dialog open)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "?" || e.metaKey || e.ctrlKey || e.altKey) return;
      if (isTextEntry(e.target) || document.querySelector("dialog[open]")) return;
      e.preventDefault();
      setSheet(true);
    };
    const onEvent = () => setSheet(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener(SHORTCUTS_EVENT, onEvent);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(SHORTCUTS_EVENT, onEvent);
    };
  }, []);
  // the header grows when a job bar appears under it: fixed panels (the side drawer) start below it, whatever its height
  const [theme] = useTheme();
  const headerRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    const root = document.documentElement;
    const set = () => {
      const rect = el.getBoundingClientRect();
      const isSidebar = rect.width < window.innerWidth * 0.5 && rect.height > window.innerHeight * 0.6;
      root.style.setProperty("--header-h", isSidebar ? "0px" : `${Math.ceil(rect.height)}px`);
    };
    set();
    const raf = requestAnimationFrame(set);
    const ro = new ResizeObserver(set);
    ro.observe(el);
    window.addEventListener("resize", set);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      window.removeEventListener("resize", set);
      root.style.removeProperty("--header-h");
    };
  }, [theme]);
  return (
    <PlayerProvider>
    <div className="ff-shell min-h-screen">
      <a
        href="#main-content"
        className="sr-only z-50 rounded-control bg-white px-3 py-2 text-sm font-medium text-indigo-700 shadow focus:not-sr-only focus:fixed focus:left-4 focus:top-2 dark:bg-zinc-900 dark:text-indigo-300"
        data-testid="skip-link"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main-content")?.focus();
        }}
      >
        {t("common.skipToContent")}
      </a>
      <header ref={headerRef} className="ff-header sticky top-0 z-30 border-b border-zinc-200 bg-white/90 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/90">
        <div className="ff-header-inner mx-auto flex min-h-14 max-w-[1600px] flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 lg:px-4 xl:gap-6">
          <div className="ff-brand flex shrink-0 items-center gap-2 whitespace-nowrap text-lg font-semibold tracking-tight">
            {/* Keep the waveform in sync with index.html and docs/assets/flacflow.svg. */}
            <svg viewBox="0 0 32 32" className="h-6 w-6 shrink-0" aria-hidden data-testid="app-logo">
              <rect width="32" height="32" rx="7" className="fill-indigo-600" />
              <path d="M7 15v2M11 11v10M15 7v18M19 12v8M23 9v14M27 14v4" stroke="var(--on-accent)" strokeWidth="2.5" fill="none" strokeLinecap="round" />
            </svg>
            FlacFlow
            {version.data && (
              <span
                className="hidden whitespace-nowrap text-xs font-normal tabular-nums text-zinc-500 dark:text-zinc-400 xl:inline"
                title={t("common.flacflowVersion")}
              >
                v{version.data.channel === "edge" ? version.data.version.split("+")[0] : version.data.version}
              </span>
            )}
            {version.data?.channel === "edge" && <DevelopmentBadge build={version.data} />}
          </div>
          <nav aria-label={t("common.main")} className="ff-nav flex gap-0.5 max-lg:order-last max-lg:w-full max-lg:overflow-x-auto xl:gap-1">
            <Link
              to={flow.workspacePath}
              className={`${NAV_LINK} ${workspaceActive ? NAV_ACTIVE : ""}`}
              aria-current={workspaceActive ? "page" : undefined}
              title={workspaceTitle}
            >
              {t("nav.workspace")}
              {flow.loaded &&
                (flow.workspacePath === "/cleanup" ? (
                  <NavBadge short="●" long={t("nav.cleanupPending")} tone="warn" testId="nav-badge-workspace" />
                ) : flow.toClean ? (
                  <NavBadge short={String(flow.todo)} long={t("common.toExportN", { n: flow.todo })} testId="nav-badge-workspace" />
                ) : (
                  <NavBadge short={String(flow.albums)} long={t("count.album", { n: flow.albums })} testId="nav-badge-workspace" />
                ))}
            </Link>
            <Link to="/library" className={NAV_LINK} activeProps={{ className: NAV_ACTIVE }}>
              {t("nav.library")}
            </Link>
            <ToolsMenu className={NAV_LINK} activeClassName={NAV_ACTIVE} />
            <Link to="/settings" activeOptions={{ includeSearch: false }} className={NAV_LINK} activeProps={{ className: NAV_ACTIVE }}>
              {t("nav.settings")}
            </Link>
          </nav>
          <div className="ff-header-actions ml-auto flex min-w-0 items-center gap-1 xl:gap-3">
            <PurchasesBell />
            <CommandMenu path={path} workspacePath={flow.workspacePath} toClean={flow.toClean} onShortcuts={() => setSheet(true)} workbenchCommands={workbenchCommands} workspaceCommands={workspaceCommands} />
            <ShortcutButton onClick={() => setSheet(true)} />
          </div>
        </div>
        {disconnected && <p role="status" className="bg-amber-100 px-4 py-1 text-center text-xs text-amber-900">{t("ui.reconnecting")}</p>}
        <JobsBar />
      </header>
      <main id="main-content" tabIndex={-1} className="ff-main mx-auto outline-none max-w-[1600px] px-4 pb-[calc(1.5rem+var(--player-h,0px))] pt-9">
        <WorkbenchCommandsProvider value={setWorkbenchCommands}>
          <WorkspaceCommandsProvider value={setWorkspaceCommands}>
            <Outlet />
          </WorkspaceCommandsProvider>
        </WorkbenchCommandsProvider>
      </main>
      <ShortcutSheet open={sheet} onClose={() => setSheet(false)} />
      <PlayerBar />
      <Toaster />
    </div>
    </PlayerProvider>
  );
}

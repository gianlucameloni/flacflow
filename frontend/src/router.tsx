import {
  createHashHistory,
  createRootRoute,
  createRoute,
  createRouter,
  redirect,
} from "@tanstack/react-router";
import { type ReactNode, Suspense, lazy } from "react";
import { Layout } from "./components/Layout";
import { Spinner } from "./components/ui/Spinner";
import { tNow } from "./i18n";
import { WorkspacePage } from "./pages/WorkspacePage";

// route-level code splitting: the album page (tag grid) and settings load on demand
const AlbumPage = lazy(() => import("./pages/AlbumPage").then((m) => ({ default: m.AlbumPage })));
const ExportPage = lazy(() => import("./pages/ExportPage").then((m) => ({ default: m.ExportPage })));
const ComparePage = lazy(() => import("./pages/ComparePage").then((m) => ({ default: m.ComparePage })));
const FolderCheckPage = lazy(() => import("./pages/ToolPages").then((m) => ({ default: m.FolderCheckPage })));
const ApplyStructurePage = lazy(() => import("./pages/ToolPages").then((m) => ({ default: m.ApplyStructurePage })));
const ToolsPage = lazy(() => import("./pages/ToolsPage").then((m) => ({ default: m.ToolsPage })));
const SettingsPage = lazy(() => import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const lazyPage = (node: ReactNode) => (
  <Suspense
    fallback={
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {tNow()("common.loading")}
      </p>
    }
  >
    {node}
  </Suspense>
);

const rootRoute = createRootRoute({ component: Layout });

const indexRoute = createRoute({ getParentRoute: () => rootRoute, path: "/", component: WorkspacePage });
const albumRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/album/$albumId",
  // ?focus=ALBUMARTIST: select the album's tracks and put the cursor in that field (a missing tag in the status)
  validateSearch: (s: Record<string, unknown>): { focus?: string } => (typeof s.focus === "string" && s.focus ? { focus: s.focus } : {}),
  component: function AlbumRoute() {
    const { albumId } = albumRoute.useParams();
    const { focus } = albumRoute.useSearch();
    return lazyPage(<AlbumPage albumId={Number(albumId)} focusTag={focus} />);
  },
});
const exportRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/export",
  // ?view=history opens the "Storico" view of the Export page; the old ?view=verify moved to Tools › Folder check
  // ?exclude=1,2: album ids left out of the selection (the blocked ones, from «Esporta N pronti»)
  validateSearch: (s: Record<string, unknown>): { view?: "history" | "verify"; exclude?: string } => ({
    ...(s.view === "history" || s.view === "verify" ? { view: s.view } : {}),
    ...(typeof s.exclude === "string" && s.exclude ? { exclude: s.exclude } : {}),
  }),
  beforeLoad: ({ search }) => {
    if (search.view === "verify") throw redirect({ to: "/tools/folder-check", replace: true });
  },
  component: () => lazyPage(<ExportPage />),
});
// old #/compare: keeps any search params
const oldCompareRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/compare",
  beforeLoad: ({ location }) => {
    throw redirect({ to: "/tools/compare", search: location.search as Record<string, unknown>, replace: true });
  },
});
const toolsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools",
  component: () => lazyPage(<ToolsPage />),
});
const compareRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools/compare",
  component: () => lazyPage(<ComparePage />),
});
const folderCheckRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools/folder-check",
  component: () => lazyPage(<FolderCheckPage />),
});
const applyStructureRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools/apply-structure",
  component: () => lazyPage(<ApplyStructurePage />),
});
const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  // ?tab=export opens Impostazioni › Export (e.g. from the "Modifica profili" link of the Export page);
  // the old names (file, template, ...) are mapped by the page (settingsTabOf)
  validateSearch: (s: Record<string, unknown>): { tab?: string } => (typeof s.tab === "string" && /^[a-z-]{1,24}$/.test(s.tab) ? { tab: s.tab } : {}),
  component: () => lazyPage(<SettingsPage />),
});

const routeTree = rootRoute.addChildren([indexRoute, albumRoute, exportRoute, oldCompareRoute, toolsRoute, compareRoute, folderCheckRoute, applyStructureRoute, settingsRoute]);

// Hash history keeps every URL relative to the page, so the app works behind any reverse-proxy path.
export const router = createRouter({ routeTree, history: createHashHistory() });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

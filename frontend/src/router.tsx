import {
  createHashHistory,
  createRootRoute,
  createRoute,
  createRouter,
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
  component: function AlbumRoute() {
    const { albumId } = albumRoute.useParams();
    return lazyPage(<AlbumPage albumId={Number(albumId)} />);
  },
});
const exportRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/export",
  // ?view=history opens the "Storico" view of the Export page, ?view=verify the "Verifica cartella" one
  validateSearch: (s: Record<string, unknown>): { view?: "history" | "verify" } =>
    s.view === "history" || s.view === "verify" ? { view: s.view } : {},
  component: () => lazyPage(<ExportPage />),
});
const compareRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/compare",
  component: () => lazyPage(<ComparePage />),
});
const toolsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools",
  component: () => lazyPage(<ToolsPage />),
});
const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  // ?tab=export opens Impostazioni › Export (e.g. from the "Modifica profili" link of the Export page)
  validateSearch: (s: Record<string, unknown>): { tab?: "export" } => (s.tab === "export" ? { tab: "export" } : {}),
  component: () => lazyPage(<SettingsPage />),
});

const routeTree = rootRoute.addChildren([indexRoute, albumRoute, exportRoute, compareRoute, toolsRoute, settingsRoute]);

// Hash history keeps every URL relative to the page, so the app works behind any reverse-proxy path.
export const router = createRouter({ routeTree, history: createHashHistory() });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

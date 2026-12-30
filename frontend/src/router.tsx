import {
  createHashHistory,
  createRootRoute,
  createRoute,
  createRouter,
  redirect,
} from "@tanstack/react-router";
import { type ReactNode, Suspense, lazy } from "react";
import { PageError } from "./components/ErrorBoundary";
import { Layout } from "./components/Layout";
import { Spinner } from "./components/ui/Spinner";
import { tNow } from "./i18n";
import { WorkspacePage } from "./pages/WorkspacePage";
import type { ExportAlbumSearch } from "./pages/exportReturn";
import { loadPage } from "./staleApp";

// route-level code splitting: the album page (tag grid) and settings load on demand
const AlbumPage = lazy(() => loadPage(() => import("./pages/AlbumPage")).then((m) => ({ default: m.AlbumPage })));
const ExportPage = lazy(() => loadPage(() => import("./pages/ExportPage")).then((m) => ({ default: m.ExportPage })));
const CleanupPage = lazy(() => loadPage(() => import("./pages/CleanupPage")).then((m) => ({ default: m.CleanupPage })));
const ComparePage = lazy(() => loadPage(() => import("./pages/ComparePage")).then((m) => ({ default: m.ComparePage })));
const FolderCheckPage = lazy(() => loadPage(() => import("./pages/ToolPages")).then((m) => ({ default: m.FolderCheckPage })));
const PlayerCopyPage = lazy(() => loadPage(() => import("./pages/ToolPages")).then((m) => ({ default: m.PlayerCopyPage })));
const HistoryPage = lazy(() => loadPage(() => import("./pages/ToolPages")).then((m) => ({ default: m.HistoryPage })));
const ApplyStructurePage = lazy(() => loadPage(() => import("./pages/ToolPages")).then((m) => ({ default: m.ApplyStructurePage })));
const LibraryBrowseDetail = lazy(() => loadPage(() => import("./components/LibraryBrowseDetail")).then(m => ({ default: m.LibraryBrowseDetail })));
const LibraryPage = lazy(() => loadPage(() => import("./pages/LibraryPage")).then((m) => ({ default: m.LibraryPage })));
const ToolsPage = lazy(() => loadPage(() => import("./pages/ToolsPage")).then((m) => ({ default: m.ToolsPage })));
const SettingsPage = lazy(() => loadPage(() => import("./pages/SettingsPage")).then((m) => ({ default: m.SettingsPage })));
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

// ?missing=GENRE: the By album list shows the albums that miss (or only partly have) that tag (DESIGN 18.17);
// ?coverage=1: the Tag coverage dialog is open (Tools › Tag coverage)
const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  validateSearch: (s: Record<string, unknown>): { missing?: string; coverage?: "1"; bulkfill?: "1"; view?: "review" } => ({
    ...(typeof s.missing === "string" && s.missing ? { missing: s.missing.toUpperCase() } : {}),
    ...(s.coverage === "1" || s.coverage === 1 ? { coverage: "1" as const } : {}),
    ...(s.bulkfill === "1" || s.bulkfill === 1 ? { bulkfill: "1" as const } : {}),
    ...(s.view === "review" ? { view: "review" as const } : {}),
  }),
  component: WorkspacePage,
});
const albumRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/album/$albumId",
  // ?focus=ALBUMARTIST: select the album's tracks and put the cursor in that field (a missing tag in the status)
  // ?review=cover: the album page opens that review panel (DESIGN 18.9); ?release= starts the international titles lookup from that release
  validateSearch: (s: Record<string, unknown>): { track?: number; focus?: string; review?: string; release?: string; field?: string; mode?: string } => ({
    ...(typeof s.track === "number" && Number.isSafeInteger(s.track) && s.track > 0 ? { track: s.track } : {}),
    ...(typeof s.focus === "string" && s.focus ? { focus: s.focus } : {}),
    ...(typeof s.review === "string" && s.review ? { review: s.review } : {}),
    ...(typeof s.release === "string" && s.release ? { release: s.release } : {}),
    // ?field=LABEL: the online fill review lists that field first
    ...(typeof s.field === "string" && s.field ? { field: s.field } : {}),
    // ?mode=validate: the online fill review also checks the values that are present
    ...(s.mode === "validate" ? { mode: "validate" } : {}),
  }),
  component: function AlbumRoute() {
    const { albumId } = albumRoute.useParams();
    const { track, focus, review, release, field, mode } = albumRoute.useSearch();
    return lazyPage(<AlbumPage albumId={Number(albumId)} trackId={track} focusTag={focus} review={review} release={release} field={field} mode={mode} />);
  },
});
const exportRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/export",
  // the old ?view=history moved to Tools › Export history, the old ?view=verify to Tools › Folder check
  // ?exclude=1,2: album ids left out of the selection (the blocked ones, from «Esporta N pronti»)
  // ?only=7: the selection is that one album (from «Go to export» on the album page)
  // ?selection=3:7,9 restricts the export to the picked albums of workspace 3
  // ?step=cleanup (the old place of the cleanup) goes to the Cleanup page
  validateSearch: (s: Record<string, unknown>): ExportAlbumSearch & { view?: "history" | "verify"; step?: "cleanup" } => ({
    ...(s.view === "history" || s.view === "verify" ? { view: s.view } : {}),
    ...(typeof s.exclude === "string" && s.exclude ? { exclude: s.exclude } : {}),
    ...((typeof s.only === "string" || typeof s.only === "number") && String(s.only) ? { only: String(s.only) } : {}),
    ...(s.selection !== undefined ? { selection: typeof s.selection === "string" ? s.selection : "" } : {}),
    ...(s.step === "cleanup" ? { step: "cleanup" as const } : {}),
  }),
  beforeLoad: ({ search }) => {
    if (search.view === "verify") throw redirect({ to: "/tools/folder-check", replace: true });
    if (search.step === "cleanup") throw redirect({ to: "/cleanup", replace: true });
    if (search.view === "history") throw redirect({ to: "/tools/history", replace: true });
  },
  component: () => lazyPage(<ExportPage />),
});
const cleanupRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/cleanup",
  component: () => lazyPage(<CleanupPage />),
});
// old #/compare: keeps any search params
const oldCompareRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/compare",
  beforeLoad: ({ location }) => {
    throw redirect({ to: "/tools/compare", search: location.search as Record<string, unknown>, replace: true });
  },
});
const libraryRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/library",
  component: () => lazyPage(<LibraryPage />),
});
const libraryAlbumRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/library/album/$albumId",
  validateSearch: (s: Record<string, unknown>) => ({
    ...(s.tab === "metadata" || s.tab === "files" || s.tab === "similar" ? { tab: s.tab as "metadata" | "files" | "similar" } : {}),
    ...(s.tab !== "similar" && Number.isSafeInteger(Number(s.track)) && Number(s.track) > 0 ? { track: Number(s.track) } : {}),
  }),
  component: function LibraryAlbumRoute() {
    const { albumId } = libraryAlbumRoute.useParams();
    const { tab, track } = libraryAlbumRoute.useSearch();
    return lazyPage(<LibraryBrowseDetail key={albumId} albumId={Number(albumId)} tab={tab ?? "tracks"} trackId={track} />);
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
const playerCopyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools/player-copy",
  component: () => lazyPage(<PlayerCopyPage />),
});
const historyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools/history",
  component: () => lazyPage(<HistoryPage />),
});
const applyStructureRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tools/apply-structure",
  component: () => lazyPage(<ApplyStructurePage />),
});
const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  // ?tab=<group>&section=<id> opens that section (DESIGN 18.14), e.g. ?tab=export&section=names; ?provider=<id> selects a
  // provider in Rules. The old tab names (general, providers, file, template, ...) are mapped by the page (resolveTarget)
  validateSearch: (s: Record<string, unknown>): { tab?: string; section?: string; provider?: string; focus?: string } => ({
    ...(typeof s.focus === "string" && /^\d{1,10}(-(?:flac|flac_lite|opus|m4a|mp3))?$/.test(s.focus) ? { focus: s.focus } : {}),
    ...(typeof s.tab === "string" && /^[a-z-]{1,24}$/.test(s.tab) ? { tab: s.tab } : {}),
    ...(typeof s.section === "string" && /^[a-z-]{1,24}$/.test(s.section) ? { section: s.section } : {}),
    ...((typeof s.provider === "string" || typeof s.provider === "number") && /^\d{1,9}$/.test(String(s.provider)) ? { provider: String(s.provider) } : {}),
  }),
  component: () => lazyPage(<SettingsPage />),
});

const routeTree = rootRoute.addChildren([indexRoute, albumRoute, exportRoute, cleanupRoute, oldCompareRoute, libraryRoute, libraryAlbumRoute, toolsRoute, compareRoute, folderCheckRoute, playerCopyRoute, historyRoute, applyStructureRoute, settingsRoute]);

// Hash history keeps every URL relative to the page, so the app works behind any reverse-proxy path.
export const router = createRouter({ routeTree, defaultErrorComponent: PageError, history: createHashHistory() });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

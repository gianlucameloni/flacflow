import { Link, Outlet } from "@tanstack/react-router";
import { useServerEvents } from "../api/events";
import { useUndoShortcuts } from "../hooks/useHistory";
import { Toaster } from "./Toast";

const navItems = [
  { to: "/", label: "Workspace" },
  { to: "/export", label: "Export" },
  { to: "/compare", label: "Confronto" },
  { to: "/settings", label: "Impostazioni" },
] as const;

export function Layout() {
  useServerEvents();
  useUndoShortcuts();
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-zinc-200 bg-white/90 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/90">
        <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-6 px-4">
          <div className="flex items-center gap-2 text-lg font-semibold tracking-tight">
            <span className="inline-block h-6 w-6 rounded-md bg-indigo-600" aria-hidden />
            FlacFlow
          </div>
          <nav aria-label="Principale" className="flex gap-1">
            {navItems.map((n) => (
              <Link
                key={n.to}
                to={n.to}
                activeOptions={{ exact: n.to === "/" ? false : true }}
                className="rounded-md px-3 py-1.5 text-sm font-medium text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
                activeProps={{
                  className:
                    "!bg-indigo-50 !text-indigo-700 dark:!bg-indigo-950 dark:!text-indigo-300",
                }}
              >
                {n.label}
              </Link>
            ))}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-[1600px] px-4 py-6">
        <Outlet />
      </main>
      <Toaster />
    </div>
  );
}

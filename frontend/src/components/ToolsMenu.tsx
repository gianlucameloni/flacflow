import { useNavigate, useRouterState } from "@tanstack/react-router";
import { ChevronDown, LayoutGrid } from "lucide-react";
import { useRef, useState } from "react";
import { useT } from "../i18n";
import { Popover, anchorOf, type Anchor } from "./Popover";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { TOOLS } from "./toolsList";

const ITEM = "flex w-full items-start gap-3 px-3 py-2 text-left hover:bg-zinc-100 focus:bg-zinc-100 focus:outline-none dark:hover:bg-zinc-800 dark:focus:bg-zinc-800";

/** "Tools ▾" entry of the main navigation: a dropdown with each tool (icon, name, one-line description). */
export function ToolsMenu({ className, activeClassName }: { className: string; activeClassName: string }) {
  const t = useT();
  const navigate = useNavigate();
  const loaded = useWorkspaceLoaded();
  const path = useRouterState({ select: (s) => s.location.pathname });
  const active = path === "/tools" || path.startsWith("/tools/");
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  // the Popover closes on mousedown outside it, which includes this button: do not reopen on the same click
  const closedAt = useRef(0);
  const close = () => {
    closedAt.current = Date.now();
    setAnchor(null);
  };
  const go = (to: string, search?: Record<string, string>) => {
    close();
    void navigate({ to, ...(search ? { search } : {}) });
  };
  return (
    <>
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={anchor !== null}
        data-testid="nav-tools"
        className={`inline-flex items-center gap-1 ${className} ${active ? activeClassName : ""}`}
        onClick={(e) => {
          if (Date.now() - closedAt.current < 250) return;
          setAnchor(anchorOf(e.currentTarget));
        }}
      >
        {t("nav.tools")}
        <ChevronDown size={14} aria-hidden />
      </button>
      {anchor && (
        <Popover anchor={anchor} onClose={close} className="w-80 py-1" label={t("nav.tools")}>
          {TOOLS.map((tool) => (
            <button key={tool.id} disabled={!!tool.search && !loaded} role="menuitem" tabIndex={-1} className={ITEM} data-testid={`tools-menu-${tool.id}`} onClick={() => go(tool.to, tool.search)}>
              <tool.icon size={18} aria-hidden className="mt-0.5 shrink-0 text-indigo-600 dark:text-indigo-400" />
              <span className="min-w-0">
                <span className="block font-medium">{t(tool.title)}</span>
                <span className="block text-xs text-zinc-500 dark:text-zinc-400">{tool.search && !loaded ? t("common.noWorkspaceLoaded") : t(tool.description)}</span>
              </span>
            </button>
          ))}
          <div className="my-1 border-t border-zinc-200 dark:border-zinc-700" />
          <button role="menuitem" tabIndex={-1} className={ITEM} data-testid="tools-menu-all" onClick={() => go("/tools")}>
            <LayoutGrid size={18} aria-hidden className="mt-0.5 shrink-0 text-zinc-500 dark:text-zinc-400" />
            <span className="font-medium">{t("tools.allTools")}</span>
          </button>
        </Popover>
      )}
    </>
  );
}

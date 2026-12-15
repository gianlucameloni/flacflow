import { Link } from "@tanstack/react-router";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { TOOLS } from "../components/toolsList";
import { PageHeader } from "../components/ui/PageHeader";
import { useT } from "../i18n";

/** "Strumenti": index of the tools; they work on folders and files, independent of the workspace. */
export function ToolsPage() {
  const t = useT();
  const loaded = useWorkspaceLoaded();
  return (
    <div className="space-y-4">
      <PageHeader title={t("common.tools")} subtitle={t("tools.indexSubtitle")} />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-testid="tools-index">
        {TOOLS.map((tool) => (
          <Link
            disabled={!!tool.search && !loaded}
            key={tool.id}
            to={tool.to}
            search={tool.search as never}
            data-testid={`tool-card-${tool.id}`}
            className="card flex items-start gap-3 p-4 transition-colors hover:border-indigo-400 focus-visible:outline-2 focus-visible:outline-indigo-500 dark:hover:border-indigo-500"
          >
            <tool.icon size={22} aria-hidden className="mt-0.5 shrink-0 text-indigo-600 dark:text-indigo-400" />
            <span className="min-w-0">
              <span className="block text-base font-semibold">{t(tool.title)}</span>
              <span className="block text-sm text-zinc-500 dark:text-zinc-400">{tool.search && !loaded ? t("common.noWorkspaceLoaded") : t(tool.description)}</span>
            </span>
          </Link>
        ))}
      </div>
    </div>
  );
}

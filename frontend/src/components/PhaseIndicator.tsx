import { useQuery } from "@tanstack/react-query";
import { Link, useRouterState } from "@tanstack/react-router";
import { Check, ChevronRight } from "lucide-react";
import { Fragment } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";

/**
 * «1 Workspace → 2 Export → 3 Pulizia» with live counts; the current step is highlighted.
 * Pulizia is a section of the Export page and becomes current once a run finished and is not cleaned yet.
 */
export function PhaseIndicator() {
  const t = useT();
  const path = useRouterState({ select: (s) => s.location.pathname });
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const loaded = ws.data?.status === "loaded";
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: loaded });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: loaded });
  const list = albums.data ?? [];
  const modified = list.filter((a) => a.modified_tracks > 0).length;
  const latest = runs.data?.[0];
  const toClean = !!latest && latest.status === "done" && !latest.cleanup && latest.totals.written + latest.totals.verified + latest.totals.skipped > 0;
  // albums the latest (not yet cleaned) run exported without problems are no longer "da esportare"
  const exported = new Set(
    toClean ? latest.albums.filter((a) => a.written + a.verified + a.skipped > 0 && a.error === 0 && a.verify_failed === 0).map((a) => a.album_id) : [],
  );
  const todo = list.filter((a) => !exported.has(a.id) || a.unexported_changes > 0).length;
  const exportedCount = list.length - todo;
  const onExport = path.startsWith("/export");
  const current = onExport ? (toClean ? 3 : 2) : path === "/" || path.startsWith("/album/") ? 1 : 0;
  const steps = [
    { n: 1, label: t("common.workspace"), to: "/", detail: loaded ? `${t("count.album", { n: list.length })}${modified ? ` · ${t("common.modifiedN", { n: modified })}` : ""}` : "", tip: t("common.prepareTheTags") },
    { n: 2, label: t("common.export"), to: "/export", detail: loaded ? (todo === 0 && exportedCount > 0 ? t("common.exportedN", { n: exportedCount }) : t("common.toExportN", { n: todo })) : "", tip: t("common.writeTheAlbums") },
    { n: 3, label: t("common.cleanup"), to: "/export", detail: toClean ? t("common.toDo") : "", tip: t("common.removeTheExported") },
  ] as const;
  return (
    <ol aria-label={t("common.flowPhases")} className="hidden min-w-0 items-center gap-0.5 whitespace-nowrap text-xs lg:flex xl:gap-1" data-testid="phase-indicator">
      {steps.map((s, i) => {
        const active = current === s.n;
        const done = current > s.n;
        return (
          <Fragment key={s.n}>
            {i > 0 && <ChevronRight size={12} aria-hidden className="text-zinc-400" />}
            <li className="min-w-0 shrink-0 xl:shrink">
              <Link
                to={s.to}
                title={s.detail ? `${s.label}: ${s.detail}. ${s.tip}` : s.tip}
                aria-current={active ? "step" : undefined}
                className={`inline-flex max-w-full items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-1 xl:px-2.5 ${
                  active
                    ? "border-indigo-300 bg-indigo-50 font-semibold text-indigo-800 dark:border-indigo-700 dark:bg-indigo-950 dark:text-indigo-200"
                    : "border-transparent text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
                }`}
              >
                <span className={`flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-semibold ${active ? "bg-indigo-600 text-white" : "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200"}`} aria-hidden>
                  {done ? <Check size={10} /> : s.n}
                </span>
                <span>{s.label}</span>
                {s.detail && <span className="hidden min-w-0 max-w-[11rem] truncate font-normal text-zinc-500 dark:text-zinc-400 xl:inline">{s.detail}</span>}
              </Link>
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}

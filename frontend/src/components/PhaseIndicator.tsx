import { useQuery } from "@tanstack/react-query";
import { Link, useRouterState } from "@tanstack/react-router";
import { Check, ChevronRight } from "lucide-react";
import { Fragment } from "react";
import { api } from "../api/client";
import { plural } from "../lib";

/**
 * «1 Workspace → 2 Export → 3 Pulizia» with live counts; the current step is highlighted.
 * Pulizia is a section of the Export page and becomes current once a run finished and is not cleaned yet.
 */
export function PhaseIndicator() {
  const path = useRouterState({ select: (s) => s.location.pathname });
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const loaded = ws.data?.status === "loaded";
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: loaded });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, enabled: loaded });
  const list = albums.data ?? [];
  const modified = list.filter((a) => a.modified_tracks > 0).length;
  const todo = list.length; // what is left in the workspace has not been cleaned yet
  const latest = runs.data?.[0];
  const toClean = !!latest && latest.status === "done" && !latest.cleanup && latest.totals.written + latest.totals.verified + latest.totals.skipped > 0;
  const onExport = path.startsWith("/export");
  const current = onExport ? (toClean ? 3 : 2) : path === "/" || path.startsWith("/album/") ? 1 : 0;
  const steps = [
    { n: 1, label: "Workspace", to: "/", detail: loaded ? `${list.length} album${modified ? ` · ${plural(modified, "modificato", "modificati")}` : ""}` : "", tip: "Prepara i tag: pipeline, provider e modifiche" },
    { n: 2, label: "Export", to: "/export", detail: loaded ? `${todo} da esportare` : "", tip: "Scrivi gli album nelle cartelle di destinazione" },
    { n: 3, label: "Pulizia", to: "/export", detail: toClean ? "da fare" : "", tip: "Rimuovi dal workspace gli album esportati" },
  ] as const;
  return (
    <ol aria-label="Fasi del flusso" className="hidden items-center gap-1 text-xs lg:flex" data-testid="phase-indicator">
      {steps.map((s, i) => {
        const active = current === s.n;
        const done = current > s.n;
        return (
          <Fragment key={s.n}>
            {i > 0 && <ChevronRight size={12} aria-hidden className="text-zinc-400" />}
            <li>
              <Link
                to={s.to}
                title={s.tip}
                aria-current={active ? "step" : undefined}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 ${
                  active
                    ? "border-indigo-300 bg-indigo-50 font-semibold text-indigo-800 dark:border-indigo-700 dark:bg-indigo-950 dark:text-indigo-200"
                    : "border-transparent text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
                }`}
              >
                <span className={`flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-semibold ${active ? "bg-indigo-600 text-white" : "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200"}`} aria-hidden>
                  {done ? <Check size={10} /> : s.n}
                </span>
                {s.label}
                {s.detail && <span className="font-normal text-zinc-500 dark:text-zinc-400">{s.detail}</span>}
              </Link>
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}

import { useLinkProps, useRouterState } from "@tanstack/react-router";
import { Check } from "lucide-react";
import type { ReactNode } from "react";
import { useFlowStatus } from "../hooks/useFlowStatus";
import { useT } from "../i18n";

type StepId = "albums" | "export" | "cleanup";

const BASE = "ff-flow-step inline-flex items-center gap-1.5 rounded-control px-2 py-1 text-sm font-medium";

/** A router link that says which step it is (the router itself would mark every matching link aria-current="page"). */
function StepLink({ to, current, title, className, children }: { to: "/" | "/export" | "/cleanup"; current: boolean; title?: string; className: string; children: ReactNode }) {
  const props = useLinkProps({ to });
  return (
    <a {...props} aria-current={current ? "step" : undefined} title={title} className={className}>
      {children}
    </a>
  );
}

/**
 * The three steps of the flow (albums and tags → export → cleanup), shown under the title of the Workspace, Album,
 * Export pages while a workspace is loaded. Not linear: every available step is a link (DESIGN 18.4).
 */
export function FlowSteps() {
  const t = useT();
  const flow = useFlowStatus();
  const path = useRouterState({ select: (s) => s.location.pathname });
  if (!flow.loaded) return null;
  const current: StepId = path === "/cleanup" ? "cleanup" : path === "/export" ? "export" : "albums";
  const doneAlbums = flow.exported > 0 || flow.toClean;
  const items: { id: StepId; label: string; to: "/" | "/export" | "/cleanup"; available: boolean; done: boolean; attention: boolean; why?: string }[] = [
    { id: "albums", label: t(flow.workspacePath === "/cleanup" && current !== "albums" ? "flow.editAlbums" : "flow.albums"), to: "/", available: true, done: doneAlbums, attention: false },
    { id: "export", label: t("common.export"), to: "/export", available: true, done: flow.toClean && !flow.stale && flow.todo === 0, attention: flow.stale, why: flow.stale ? t("flow.exportRedo") : undefined },
    { id: "cleanup", label: t("common.cleanup"), to: "/cleanup", available: flow.toClean, done: false, attention: false, why: flow.toClean ? undefined : t("flow.cleanupUnavailable") },
  ];
  return (
    <nav aria-label={t("flow.steps")} data-testid="flow-steps" className="ff-flow">
      <ol className="ff-flow-list flex flex-wrap items-center gap-x-1 gap-y-1">
        {items.map((it, i) => {
          const isCurrent = it.id === current;
          const marker: ReactNode = it.done && !isCurrent ? (
            <span aria-hidden className="ff-flow-marker inline-flex items-center justify-center">
              <Check size={14} aria-hidden className="text-green-700 dark:text-green-400" />
            </span>
          ) : (
            <span
              aria-hidden
              className={`ff-flow-marker flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-caption font-semibold ${
                isCurrent ? "bg-indigo-600 text-(--on-accent)" : it.available ? "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200" : "bg-zinc-100 text-zinc-400 dark:bg-zinc-800 dark:text-zinc-600"
              }`}
            >
              {i + 1}
            </span>
          );
          const content = (
            <>
              {marker}
              {it.label}
              {it.attention && <span aria-hidden className="h-2 w-2 rounded-full bg-amber-500" data-testid={`flow-attention-${it.id}`} />}
              {it.attention && <span className="sr-only">{t("flow.attention")}</span>}
              {it.done && !isCurrent && <span className="sr-only">{t("flow.done")}</span>}
            </>
          );
          return (
            <li key={it.id} className="ff-flow-item flex items-center gap-1" data-testid={`flow-step-${it.id}`} data-state={!it.available ? "unavailable" : isCurrent ? "current" : it.attention ? "attention" : it.done ? "complete" : "available"}>
              {i > 0 && <span aria-hidden className="ff-flow-sep h-px w-4 bg-zinc-300 dark:bg-zinc-700" />}
              {it.available ? (
                <StepLink
                  to={it.to}
                  current={isCurrent}
                  title={it.why}
                  className={`${BASE} ${isCurrent ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "text-zinc-700 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"}`}
                >
                  {content}
                </StepLink>
              ) : (
                <span aria-disabled="true" tabIndex={0} title={it.why} className={`${BASE} cursor-not-allowed text-zinc-400 dark:text-zinc-600`}>
                  {content}
                  <span className="sr-only">{it.why}</span>
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

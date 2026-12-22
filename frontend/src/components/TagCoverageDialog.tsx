import { useQuery } from "@tanstack/react-query";
import { ChevronRight, CloudDownload } from "lucide-react";
import { api } from "../api/client";
import type { TagCoverageRow } from "../api/types";
import { useBulkFillStart } from "../hooks/useBulkFill";
import { useT } from "../i18n";
import { SettingsLink } from "./SettingsLink";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";

/** complete / partial / missing as a stacked bar; the text alternative carries the numbers */
function CoverageBar({ row, total, label }: { row: TagCoverageRow; total: number; label: string }) {
  const pct = (n: number) => (total > 0 ? (n / total) * 100 : 0);
  return (
    <div role="img" aria-label={label} className="flex h-2.5 w-full items-stretch overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-700">
      <div className="bg-emerald-500" style={{ width: `${pct(row.complete)}%` }} />
      <div className="bg-amber-500" style={{ width: `${pct(row.partial)}%` }} />
      <div className="bg-red-500" style={{ width: `${pct(row.missing)}%` }} />
    </div>
  );
}

/**
 * Tools › Tag coverage (DESIGN 18.17): one row per tag of the schema, how many albums have it on every track,
 * on some tracks only, or on none. A row closes the dialog and filters the Workspace list to the albums that miss it.
 */
export function TagCoverageDialog({ open, onClose, onPick }: { open: boolean; onClose: () => void; onPick: (tag: string) => void }) {
  const t = useT();
  const q = useQuery({ queryKey: ["tag-coverage"], queryFn: api.tagCoverage, enabled: open });
  const rows = q.data?.tags ?? [];
  const total = q.data?.albums_total ?? 0;
  const fill = useBulkFillStart(onClose);
  const anyFillable = rows.some((r) => r.fillable && r.partial + r.missing > 0);
  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onClose}
      size="lg"
      title={t("coverage.title")}
      subtitle={t("coverage.subtitle")}
      testId="coverage-dialog"
      footer={
        <>
          <SettingsLink button search={{ tab: "albums", section: "tags" }} data-testid="coverage-edit-schema">
            {t("coverage.editSchema")}
          </SettingsLink>
          <Button icon={CloudDownload} disabled={!anyFillable || fill.isPending} onClick={() => fill.mutate(null)} title={t("coverage.fillAllHint")} data-testid="coverage-fill-all">
            {t("coverage.fillAll")}
          </Button>
          <Button variant="primary" onClick={onClose}>
            {t("common.close")}
          </Button>
        </>
      }
    >
      {q.isLoading && (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
          <Spinner /> {t("common.loading")}
        </p>
      )}
      {q.error && <Alert tone="error">{q.error.message}</Alert>}
      {q.data && rows.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("coverage.empty")}</p>}
      {rows.length > 0 && (
        <p className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-500 dark:text-zinc-400" data-testid="coverage-legend">
          <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-full bg-emerald-500" aria-hidden />{t("coverage.complete")}</span>
          <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-full bg-amber-500" aria-hidden />{t("coverage.partial")}</span>
          <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-full bg-red-500" aria-hidden />{t("coverage.missing")}</span>
        </p>
      )}
      {rows.length > 0 && (
        <ul className="@container divide-y divide-zinc-100 dark:divide-zinc-800" data-testid="coverage-rows">
          {rows.map((r) => {
            const todo = r.partial + r.missing;
            const counts = { complete: r.complete, partial: r.partial, missing: r.missing };
            return (
              <li key={r.tag} className="flex flex-col items-end gap-2 py-2 @[48rem]:flex-row @[48rem]:items-center @[48rem]:py-0">
                <button
                  type="button"
                  disabled={todo === 0}
                  onClick={() => onPick(r.tag)}
                  data-testid="coverage-row"
                  data-tag={r.tag}
                  className="grid w-full min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-2 px-2 py-2 text-left @[48rem]:flex-1 @[48rem]:grid-cols-[minmax(7rem,10rem)_6.5rem_1fr_auto] @[48rem]:gap-3 enabled:hover:bg-zinc-50 enabled:dark:hover:bg-zinc-800/50"
                >
                  <span className="truncate font-mono text-sm font-medium">{r.tag}</span>
                  <span>
                    <Badge tone={r.level === "required" ? "accent" : "neutral"}>{t(r.level === "required" ? "coverage.required" : "coverage.recommended")}</Badge>
                  </span>
                  <span className="col-span-full min-w-0 space-y-1 @[48rem]:col-span-1">
                    <CoverageBar row={r} total={total} label={t("coverage.barLabel", { tag: r.tag, total, ...counts })} />
                    <span className="block text-xs text-zinc-500 dark:text-zinc-400" data-testid="coverage-counts">
                      {t("coverage.counts", counts)}
                    </span>
                  </span>
                  <span className="col-span-full inline-flex min-w-28 @[48rem]:col-span-1 items-center justify-end gap-1 text-sm text-indigo-600 dark:text-indigo-400">
                    {todo === 0 ? (
                      <span className="text-zinc-500 dark:text-zinc-400">{t("coverage.allGood")}</span>
                    ) : (
                      <>
                        {t("coverage.showAlbums")} <ChevronRight size={14} aria-hidden />
                      </>
                    )}
                  </span>
                </button>
                {r.fillable && todo > 0 && (
                  <Button size="sm" icon={CloudDownload} disabled={fill.isPending} onClick={() => fill.mutate([r.tag])} title={t("coverage.fillHint", { tag: r.tag })} data-testid="coverage-fill" data-tag={r.tag}>
                    {t("coverage.fill")}
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Dialog>
  );
}

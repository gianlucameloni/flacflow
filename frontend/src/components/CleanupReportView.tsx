import { ArrowRight } from "lucide-react";
import type { CleanupReport } from "../api/types";
import { Alert } from "./ui/Alert";
import { useT } from "../i18n";

/** Result of a cleanup, including archived originals, deletions and any failures. */
export function CleanupReportView({ report }: { report: CleanupReport }) {
  const t = useT();
  const copyOnly = !!report.copy_only;
  const archived = (copyOnly ? report.copied : report.moved) ?? [];
  const failed = report.failed ?? [];
  const otherErrors = failed.length > 0 ? [] : report.errors;
  const skipped = report.skipped_count ?? 0;
  const overwritten = report.overwritten_count ?? 0;
  const renamed = report.renamed_count ?? 0;
  const notMoved = report.not_moved ?? [];
  const dirs = report.archive_dirs && report.archive_dirs.length > 0 ? report.archive_dirs : report.archive_dir ? [report.archive_dir] : [];
  const what =
    report.mode === "keep"
      ? t("export.sourceFilesLeft")
      : report.mode === "archive"
        ? t(copyOnly ? "export.itemsCopiedN" : "export.itemsArchivedN", { n: archived.length })
        : t("export.itemsDeletedN", { n: report.deleted.length });
  return (
    <div className="space-y-2 text-sm" data-testid="cleanup-done">
      <p>
        {t("export.cleanupDoneParen", {
          what,
          left: report.left.length > 0 ? `, ${t("export.leftAudioFiles", { n: report.left.length })}` : "",
          errors: report.errors.length > 0 ? `, ${t("count.error", { n: report.errors.length })}` : "",
        })}
      </p>
      {copyOnly && <p>{t("cleanup.copySourcesKept")}</p>}
      {archived.length > 0 && (
        <div data-testid={copyOnly ? "cleanup-copied" : "cleanup-moved"}>
          <div className="text-xs font-medium text-zinc-600 dark:text-zinc-400">
            {t.rich(copyOnly ? "export.copiedToDir" : "export.movedToDir", { dir: dirs.length > 0 ? <span className="font-mono">{dirs.join(", ")}</span> : t("export.archiveWord") })}
          </div>
          <ul className="mt-1 space-y-1 text-xs">
            {archived.map((m) => (
              <li key={m.to} className="rounded-chip bg-zinc-100 p-2 dark:bg-zinc-800">
                <span className="break-all font-mono">{m.from}</span>
                <ArrowRight size={12} aria-hidden className="mx-1 inline" />
                <span className="break-all font-mono">{m.to}</span>
                <span className="ml-2 text-zinc-500 dark:text-zinc-400">
                  {m.kind === "folder" ? t("export.kindFolder") : m.kind === "zip" ? "ZIP" : t("export.kindFile")} · {t("count.file", { n: m.files })}
                  {m.renamed ? t("export.renamedNameAlready") : ""}
                  {m.archive_only && <> · {t("cleanup.archiveOnly")}</>}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {(skipped > 0 || overwritten > 0 || renamed > 0) && (
        <div className="space-y-1 text-xs" data-testid="cleanup-conflicts">
          {skipped > 0 && <div>{t(copyOnly ? "archive.skippedCopyN" : "archive.skippedN", { n: skipped })}</div>}
          {overwritten > 0 && <div>{t("archive.overwrittenN", { n: overwritten })}</div>}
          {renamed > 0 && <div>{t("archive.renamedN", { n: renamed })}</div>}
          {(report.skipped ?? []).length > 0 && (
            <ul className="list-disc pl-4" data-testid="cleanup-skipped">
              {(report.skipped ?? []).map((x) => (
                <li key={x.to}>
                  <span className="break-all font-mono">{x.from}</span>: {t.msg(x.reason)}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {notMoved.length > 0 && (
        <div className="text-xs" data-testid="cleanup-not-moved">
          {t.rich("archive.notMovedList", { list: <span className="break-all font-mono">{notMoved.join(", ")}</span> })}
        </div>
      )}
      {failed.length > 0 && (
        <Alert tone="error" title={t(copyOnly ? "export.notCopiedThe" : "export.notMovedThe")} data-testid="cleanup-failed">
          <ul className="list-disc pl-4 text-xs">
            {failed.map((f) => (
              <li key={f.from}>
                <span className="font-mono">{f.from}</span>: {t.msg(f.reason)}
              </li>
            ))}
          </ul>
        </Alert>
      )}
      {otherErrors.length > 0 && (
        <Alert tone="warn">
          <ul className="list-disc pl-4 text-xs">
            {otherErrors.map((e, i) => (
              <li key={i}>{t.msg(e)}</li>
            ))}
          </ul>
        </Alert>
      )}
    </div>
  );
}

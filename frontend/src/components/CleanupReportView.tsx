import { ArrowRight } from "lucide-react";
import type { CleanupReport } from "../api/types";
import { plural } from "../lib";
import { Alert } from "./ui/Alert";

/** Result of a cleanup: what was left, moved (archive) or deleted, and what failed and why. */
export function CleanupReportView({ report }: { report: CleanupReport }) {
  const moved = report.moved ?? [];
  const failed = report.failed ?? [];
  const otherErrors = failed.length > 0 ? [] : report.errors;
  const what =
    report.mode === "keep"
      ? "file sorgente lasciati"
      : report.mode === "archive"
        ? `${plural(moved.length, "elemento archiviato", "elementi archiviati")}`
        : `${plural(report.deleted.length, "elemento eliminato", "elementi eliminati")}`;
  return (
    <div className="space-y-2 text-sm" data-testid="cleanup-done">
      <p>
        Pulizia eseguita ({what}
        {report.left.length > 0 ? `, ${report.left.length} file audio non esportati rimasti` : ""}
        {report.errors.length > 0 ? `, ${plural(report.errors.length, "errore", "errori")}` : ""}).
      </p>
      {moved.length > 0 && (
        <div data-testid="cleanup-moved">
          <div className="text-xs font-medium text-zinc-600 dark:text-zinc-400">
            Spostati in {report.archive_dir ? <span className="font-mono">{report.archive_dir}</span> : "archivio"}
          </div>
          <ul className="mt-1 space-y-1 text-xs">
            {moved.map((m) => (
              <li key={m.to} className="rounded bg-zinc-100 p-2 dark:bg-zinc-800">
                <span className="break-all font-mono">{m.from}</span>
                <ArrowRight size={12} aria-hidden className="mx-1 inline" />
                <span className="break-all font-mono">{m.to}</span>
                <span className="ml-2 text-zinc-500 dark:text-zinc-400">
                  {m.kind === "folder" ? "cartella" : m.kind === "zip" ? "ZIP" : "file"} · {plural(m.files, "file", "file")}
                  {m.renamed ? " · rinominato (nome già presente)" : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {failed.length > 0 && (
        <Alert tone="error" title="Non spostati: la sorgente è rimasta dov'era" data-testid="cleanup-failed">
          <ul className="list-disc pl-4 text-xs">
            {failed.map((f) => (
              <li key={f.from}>
                <span className="font-mono">{f.from}</span>: {f.reason}
              </li>
            ))}
          </ul>
        </Alert>
      )}
      {otherErrors.length > 0 && (
        <Alert tone="warn">
          <ul className="list-disc pl-4 text-xs">
            {otherErrors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </Alert>
      )}
    </div>
  );
}

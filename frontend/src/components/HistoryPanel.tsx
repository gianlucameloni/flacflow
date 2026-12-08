import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, ChevronDown, ChevronLeft, ChevronRight, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, destLabel, type HistoryFileInfo, type HistoryRunInfo } from "../api/types";
import { fmtDateTime } from "../lib";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { Spinner } from "./ui/Spinner";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";
import { msgCode, useT } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const fmtSize = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(".", ",")} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);

function FileRow({ f }: { f: HistoryFileInfo }) {
  const t = useT();
  return (
    <li className="flex flex-wrap items-center gap-2 px-2 py-1">
      <span className="rounded bg-zinc-200 px-1 dark:bg-zinc-700">{t.msg(f.label)}</span>
      <span className="min-w-0 flex-1 break-all font-mono">
        {f.kind === "cover" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">{t("tools.cover")}</span>}
        {f.kind === "extra" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">{t("tools.extra")}</span>}
        {f.kind === "manifest" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">{t("tools.manifest")}</span>}
        {f.kind === "playlist" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">{t("tools.playlist")}</span>}
        {f.kind === "checksum" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">{t("tools.checksum")}</span>}
        {f.dest_path}
      </span>
      <span className="text-zinc-500 dark:text-zinc-400">{fmtSize(f.size)}</span>
      {f.status === "written" && <Badge title={t("tools.verificationDisabledIn")}>{t("tools.notVerified")}</Badge>}
      {f.removed_at ? (
        <Badge title={`${fmtDateTime(f.removed_at)}`}>
          {t("tools.removedFile")}{f.removed_reason ? `: ${f.removed_reason}` : ""}
        </Badge>
      ) : (
        <>
          <Badge tone="ok">
            <Check size={12} aria-hidden />
            {t("tools.written")}
          </Badge>
        </>
      )}
      <div className="w-full text-zinc-500 dark:text-zinc-400">
        {f.album_artist && `${f.album_artist} — `}
        {f.album_title}
        {f.src_rel && <span className="ml-2 font-mono">{f.src_rel}</span>}
      </div>
    </li>
  );
}

function RunFiles({ run }: { run: HistoryRunInfo }) {
  const t = useT();
  const [offset, setOffset] = useState(0);
  const q = useQuery({ queryKey: ["history-files", run.id, offset], queryFn: () => api.exportHistoryFiles(run.id, offset) });
  if (q.isLoading)
    return (
      <p className="flex items-center gap-2 px-3 py-2 text-xs text-zinc-500 dark:text-zinc-400">
        <Spinner size={14} /> {t("common.loading")}
      </p>
    );
  if (q.error) return <Alert tone="error" className="m-3">{errMsg(q.error)}</Alert>;
  const d = q.data!;
  return (
    <div className="space-y-1 px-3 pb-3" data-testid="history-files">
      <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {d.files.map((f) => (
          <FileRow key={f.id} f={f} />
        ))}
        {d.files.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">{t("tools.noFiles")}</li>}
      </ul>
      {d.total > 200 && (
        <div className="flex items-center gap-2 text-xs">
          <Button size="sm" iconOnly icon={ChevronLeft} label={t("tools.previousPage")} disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 200))} />
          {t("tools.rangeOfTotal", { from: offset + 1, to: Math.min(offset + 200, d.total), total: d.total })}
          <Button size="sm" iconOnly icon={ChevronRight} label={t("tools.nextPage")} disabled={offset + 200 >= d.total} onClick={() => setOffset(offset + 200)} />
        </div>
      )}
    </div>
  );
}

/** How long the history is kept (DESIGN 14.5): older entries are deleted at startup and once a day. */
function RetentionField() {
  const t = useT();
  const qc = useQueryClient();
  const g = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const [text, setText] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (days: number) => api.putGeneralSettings({ history_retention_days: days }),
    onSuccess: () => {
      setText(null);
      toast(t("tools.historyRetentionSaved"));
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
      void qc.invalidateQueries({ queryKey: ["export-history"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  if (!g.data) return null;
  const value = text ?? String(g.data.history_retention_days);
  const n = Number(value);
  const valid = value.trim() !== "" && Number.isInteger(n) && n >= 0;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="history-retention">
      <label htmlFor="history-retention-days">{t("tools.keepHistoryFor")}</label>
      <input
        id="history-retention-days"
        className="input w-20"
        type="number"
        min={0}
        value={value}
        onChange={(e) => setText(e.target.value)}
        aria-describedby="history-retention-help"
      />
      <span>{t("tools.days")}</span>
      <Button size="sm" disabled={!valid || text === null || save.isPending} onClick={() => save.mutate(n)}>
        {t("common.save")}
      </Button>
      <span id="history-retention-help" className="text-xs text-zinc-500 dark:text-zinc-400">
        {t("tools.retentionHelp", { n: g.data.default_history_retention_days })}
      </span>
    </div>
  );
}

export function HistoryPanel() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["export-history"], queryFn: api.exportHistory });
  const [open, setOpen] = useState<number | null>(null);
  const [forget, setForget] = useState<HistoryRunInfo | "all" | null>(null);
  const done = () => {
    setForget(null);
    void qc.invalidateQueries({ queryKey: ["export-history"] });
  };
  const forgetRun = useMutation({
    mutationFn: (id: number) => api.forgetHistoryRun(id),
    onSuccess: () => (toast(t("tools.runForgotten")), done()),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const forgetAll = useMutation({
    mutationFn: () => api.forgetHistoryAll(),
    onSuccess: () => (toast(t("tools.historyCleared")), done()),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const runs = q.data?.runs ?? [];
  return (
    <div className="space-y-4" data-testid="history-panel">
      <div className="card space-y-2 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-lg font-semibold">{t("tools.exportHistory")}</h2>
          <Button variant="danger-ghost" icon={Trash2} className="ml-auto" disabled={runs.length === 0} onClick={() => setForget("all")}>
            {t("tools.clearHistory")}
          </Button>
        </div>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          {t("tools.listOfThe")}
        </p>
        <RetentionField />
      </div>
      {q.isLoading && (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
          <Spinner /> {t("common.loading")}
        </p>
      )}
      {q.data && runs.length === 0 && <EmptyState title={t("tools.noExportsRecorded")} />}
      {runs.length > 0 && (
        <ul className="card divide-y divide-zinc-100 dark:divide-zinc-800">
          {runs.map((r) => (
            <li key={r.id} data-testid="history-run">
              <div className="flex items-center gap-4 px-3 py-2 text-sm">
                <button className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap font-medium hover:underline" onClick={() => setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}>
                  {open === r.id ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} {fmtDateTime(r.finished_at)}
                </button>
                <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1">
                <span className="min-w-0 max-w-full truncate font-mono text-xs text-zinc-500 dark:text-zinc-400" title={r.workspace_rel || undefined}>{r.workspace_rel || t("tools.sourceRoot")}</span>
                {r.kind === "restructure" ? (
                  <>
                    <Badge tone="info">{t("tools.applyStructure")}</Badge>
                    <span className="text-xs">{t("tools.filesMovedN", { n: r.restructured ?? 0 })}</span>
                  </>
                ) : (
                  <span className="text-zinc-500 dark:text-zinc-400">{t("tools.profileNamed", { name: t.msg(r.profile_name) })}</span>
                )}
                {DESTINATIONS.map((d) => {
                  const c = r.counts[d];
                  return (
                    c && (
                      <span key={d} className="text-xs">
                        <strong>{d === "opus" ? (c.label ? t.msg(c.label) : destLabel(d)) : destLabel(d)}</strong> {t("tools.presentN", { n: c.present })}
                        {c.removed > 0 && <span className="text-zinc-500 dark:text-zinc-400"> · {t("tools.removedN", { n: c.removed })}</span>}
                      </span>
                    )
                  );
                })}
                {r.automatic && (
                  <>
                    <Badge tone={msgCode(r.auto_outcome) === "auto.needs_attention" ? "warn" : "info"}>{t("tools.automaticMode")}</Badge>
                    {r.auto_outcome && <span className="text-xs text-zinc-600 dark:text-zinc-400">{t.msg(r.auto_outcome)}</span>}
                  </>
                )}
                {(r.archived ?? 0) > 0 && <Badge tone="info">{t("tools.originalsArchivedN", { n: r.archived! })}</Badge>}
                </div>
                <Button size="sm" variant="danger-ghost" className="shrink-0" onClick={() => setForget(r)}>
                  {t("tools.forgetThisRun")}
                </Button>
              </div>
              {open === r.id && <RunFiles run={r} />}
            </li>
          ))}
        </ul>
      )}
      {(q.data?.archive.length ?? 0) > 0 && (
        <div className="card space-y-2 p-4" data-testid="history-archive">
          <h2 className="text-lg font-semibold">{t("tools.archivedOriginals")}</h2>
          <p className="text-sm text-zinc-500 dark:text-zinc-400">
            {t("tools.whereTheOriginals")}
          </p>
          <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
            {q.data!.archive.map((m) => (
              <li key={m.id} className="px-2 py-1">
                <span className="break-all font-mono">{m.from}</span>
                <ArrowRight size={12} aria-hidden className="mx-1 inline" />
                <span className="break-all font-mono">{m.to}</span>
                <span className="ml-2 text-zinc-500 dark:text-zinc-400">
                  {fmtDateTime(m.moved_at)} · {m.kind === "folder" ? t("export.kindFolder") : t("export.kindFile")} · {t("count.file", { n: m.files })}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <ConfirmDialog
        open={forget !== null}
        title={forget === "all" ? t("tools.clearTheHistory") : t("tools.forgetThisRun2")}
        message={
          forget === "all"
            ? t("tools.allHistoryEntries")
            : t("tools.theEntriesOf")
        }
        confirmLabel={forget === "all" ? t("tools.clearHistory") : t("tools.forgetRun")}
        danger
        onConfirm={() => (forget === "all" ? forgetAll.mutate() : forget && forgetRun.mutate(forget.id))}
        onCancel={() => setForget(null)}
      />
    </div>
  );
}

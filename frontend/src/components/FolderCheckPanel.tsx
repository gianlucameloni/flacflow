import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FolderOpen, ShieldCheck, Square } from "lucide-react";
import { useRouterState } from "@tanstack/react-router";
import { ConsistencyForm, Comparison } from "./Consistency";
import { useState } from "react";
import { api } from "../api/client";
import type { FolderCheckFile, FolderCheckReport } from "../api/types";
import { fmtDateTime } from "../lib";
import { AuditSchedule } from "./AuditSchedule";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Progress } from "./ui/Progress";
import { Segmented } from "./ui/Tabs";
import { labelMap, useT } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const TONE = { ok: "ok", warning: "warn", error: "error" } as const;
const LABEL = labelMap<"ok" | "warning" | "error">("checkStatus");

function FileRow({ f }: { f: FolderCheckFile }) {
  const t = useT();
  return (
    <li className="flex flex-wrap items-start gap-2 px-2 py-1" data-testid="check-file" data-status={f.status}>
      <Badge tone={TONE[f.status]}>{LABEL[f.status]}</Badge>
      <span className="rounded-chip bg-zinc-200 px-1 uppercase dark:bg-zinc-700">{f.format}</span>
      <span className="min-w-0 flex-1 break-all font-mono">{f.path}</span>
      {f.issues.length > 0 && (
        <ul className="w-full list-disc pl-6 text-zinc-600 dark:text-zinc-400">
          {f.issues.map((i, n) => (
            <li key={n} className={i.level === "error" ? "text-red-700 dark:text-red-400" : "text-amber-700 dark:text-amber-400"}>
              {t.msg(i.message)}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Report({ rep }: { rep: FolderCheckReport }) {
  const t = useT();
  const [filter, setFilter] = useState<"problems" | "all">("problems");
  const tot = rep.totals;
  const files = filter === "problems" ? rep.files.filter((f) => f.status !== "ok") : rep.files;
  const problems = tot.errors + tot.manifest_problems + (tot.checksum_problems ?? 0);
  return (
    <div className="space-y-3" data-testid="check-report">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <strong>{rep.folder}</strong>
        <span className="text-zinc-500 dark:text-zinc-400">{fmtDateTime(rep.finished_at)}</span>
        {rep.cancelled && <Badge tone="warn">{t("tools.stopped")}</Badge>}
        <Badge tone={problems > 0 ? "error" : tot.warnings > 0 ? "warn" : "ok"}>
          {problems > 0 ? t("count.problem", { n: problems }) : tot.warnings > 0 ? t("count.warning", { n: tot.warnings }) : t("tools.noProblems")}
        </Badge>
        <a className="btn ml-auto" href="api/folder-check/report?download=true" download data-testid="check-download">
          <Download size={14} aria-hidden /> {t("tools.downloadTheReport")}
        </a>
      </div>
      {rep.duplicates && (
        <div className="space-y-2" data-testid="audio-duplicates">
          <h3 className="font-semibold">{t("tools.audioDuplicates", { n: rep.duplicates.length })}</h3>
          <p className="text-sm">{t("tools.duplicatesHelp")}</p>
          {rep.duplicates.map((paths) => (
            <details key={paths[0]} className="text-sm">
              <summary className="cursor-pointer break-all">{paths[0]} ({paths.length})</summary>
              <ul className="ml-4 break-all font-mono text-xs">
                {paths.map((path) => <li key={path}>{path}</li>)}
              </ul>
            </details>
          ))}
        </div>
      )}
      {rep.error && <Alert tone="error">{t.msg(rep.error)}</Alert>}
      <p className="text-sm" data-testid="check-totals">
        {t("tools.checkedSummary", { files: t("tools.filesCheckedN", { n: tot.files }), ok: tot.ok, warnings: t("count.warning", { n: tot.warnings }), errors: t("count.error", { n: tot.errors }) })}
        {rep.manifests.length > 0 && `; ${t("tools.manifestDiffs", { n: tot.manifest_problems })}`}
        {(rep.checksums ?? []).length > 0 && `; ${t("tools.checksumDiffs", { n: tot.checksum_problems ?? 0 })}`}.
      </p>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t("tools.requiredTagsSource", { source: rep.required_tags_source === "common" ? t("tools.checkRequiredTags") : t("tools.theRuleS") })}{" "}
        <span className="font-mono">{rep.required_tags.join(", ")}</span>
      </p>
      {rep.manifests.map((m) => {
        const x = m.manifest;
        const bad = x.mismatched.length + x.missing.length + (x.error ? 1 : 0);
        return (
          <div key={m.folder} className="rounded-chip border border-zinc-200 p-2 text-xs dark:border-zinc-800" data-testid="check-manifest">
            <div className="flex flex-wrap items-center gap-2">
              <strong>flacflow.json</strong> <span className="font-mono">{m.folder}</span>
              <Badge tone={bad ? "error" : "ok"}>{bad ? t("count.difference", { n: bad }) : t("tools.filesMatch", { ok: x.ok, checked: x.checked })}</Badge>
            </div>
            {x.error && <div className="text-red-700 dark:text-red-400">{t.msg(x.error)}</div>}
            {x.mismatched.length > 0 && (
              <ul className="list-disc pl-5">
                {x.mismatched.map((e) => (
                  <li key={e.path} className="break-all">
                    <span className="font-mono">{e.path}</span>: {t.msg(e.reason)}
                  </li>
                ))}
              </ul>
            )}
            {x.missing.length > 0 && (
              <ul className="list-disc pl-5">
                {x.missing.map((e) => (
                  <li key={e} className="break-all">
                    <span className="font-mono">{e}</span>{t("tools.fileMissing")}
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
      {(rep.checksums ?? []).map((c) => {
        const bad = c.mismatched.length + c.missing.length + (c.error ? 1 : 0);
        return (
          <div key={`${c.folder}/${c.file}`} className="rounded-chip border border-zinc-200 p-2 text-xs dark:border-zinc-800" data-testid="check-checksum">
            <div className="flex flex-wrap items-center gap-2">
              <strong className="font-mono">{c.file}</strong> <span className="font-mono">{c.folder}</span>
              <Badge tone={bad ? "error" : "ok"}>{bad ? t("count.difference", { n: bad }) : t("tools.filesMatch", { ok: c.ok, checked: c.checked })}</Badge>
            </div>
            {c.error && <div className="text-red-700 dark:text-red-400">{t.msg(c.error)}</div>}
            {c.mismatched.length > 0 && (
              <ul className="list-disc pl-5">
                {c.mismatched.map((e) => (
                  <li key={e.path} className="break-all">
                    <span className="font-mono">{e.path}</span>: {t.msg(e.reason)}
                  </li>
                ))}
              </ul>
            )}
            {c.missing.length > 0 && (
              <ul className="list-disc pl-5">
                {c.missing.map((e) => (
                  <li key={e} className="break-all">
                    <span className="font-mono">{e}</span>{t("tools.fileMissing")}
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
      <Segmented
        size="sm"
        label={t("tools.whichFilesTo")}
        value={filter}
        onChange={setFilter}
        items={[
          { value: "problems", label: t("tools.onlyWithProblems") },
          { value: "all", label: t("common.all") },
        ]}
      />
      <ul className="max-h-[28rem] divide-y divide-zinc-100 overflow-auto rounded-chip border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {files.map((f) => (
          <FileRow key={f.path} f={f} />
        ))}
        {files.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">{t("tools.noFilesTo")}</li>}
      </ul>
      {rep.truncated > 0 && <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("tools.andOthersInReport", { n: rep.truncated })}</p>}
    </div>
  );
}

/** "Verifica cartella" (DESIGN 14.4): decode, tags, cover and manifest of a folder under the export roots. */
export function FolderCheckPanel() {
  const t = useT();
  const qc = useQueryClient();
  const [duplicates, setDuplicates] = useState(false);
  const [picker, setPicker] = useState(false);
  const initial = useRouterState({ select: s => s.location.state.checkFolder });
  const [path, setPath] = useState(initial ?? "");
  const [mode, setMode] = useState<"integrity" | "consistency" | null>(initial ? "consistency" : null);
  const st = useQuery({ queryKey: ["folder-check"], queryFn: api.folderCheckState, refetchInterval: (q) => (q.state.data?.running ? 3000 : false) });
  const hasReport = !!st.data?.has_report && !st.data?.running;
  const report = useQuery({ queryKey: ["folder-check-report", st.data?.report_id], queryFn: api.folderCheckReport, enabled: hasReport, gcTime: 0 });
  const start = useMutation({
    mutationFn: () => api.folderCheckStart(path, duplicates),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["folder-check"] }),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const stop = useMutation({ mutationFn: api.folderCheckCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["folder-check"] }) });
  const running = !!st.data?.running;
  const active = (running || !mode) ? (st.data?.consistency ? "consistency" : "integrity") : mode;
  const comparing = active === "consistency";
  return (
    <div className="space-y-4" data-testid="folder-check-panel">
      <Segmented label={t("common.folderCheck")} value={active} onChange={v => { if (!running) setMode(v); }}
        items={[{ value: "integrity", label: t("cons.integrity"), disabled: running }, { value: "consistency", label: t("cons.title"), disabled: running }]} />
      <div className="card space-y-3 p-4">
        {comparing ? <p className="text-sm">{t("cons.intro")}</p> : <>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          {t.rich("tools.folderCheckIntro", { flac: <code>flac -t</code>, json: <code>flacflow.json</code> })}
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={duplicates} disabled={running || start.isPending}
            onChange={(e) => setDuplicates(e.target.checked)} />
          {t("tools.findDuplicates")}
        </label></> }
        <div className="flex flex-wrap items-center gap-2">
          <Button icon={FolderOpen} onClick={() => setPicker(true)} disabled={running}>
            {t("tools.chooseFolder")}
          </Button>
          <span className="min-w-0 break-all font-mono text-xs" data-testid="check-path">
            {(running ? st.data?.folder : path) || t("tools.noFolderChosen")}
          </span>
          {running ? (
            <Button icon={Square} onClick={() => stop.mutate()} disabled={stop.isPending}>
              {t("common.stop")}
            </Button>
          ) : comparing ? null : (
            <Button variant="primary" icon={ShieldCheck} disabled={!path || start.isPending} onClick={() => start.mutate()} data-testid="check-start">
              {t("tools.startCheck")}
            </Button>
          )}
        </div>
        {comparing && <ConsistencyForm path={path} running={running} />}
        {running && st.data && !st.data.total && <p role="status">{t("ui.inventory", { n: st.data.counts.found ?? 0 })}</p>}
        {running && st.data && st.data.total > 0 && <Progress size="sm" done={st.data.done} total={st.data.total} label={t("common.folderCheck")} detail={`${st.data.done}/${st.data.total}`} />}
      </div>
      {!comparing && <AuditSchedule path={path} duplicates={duplicates} />}
      {hasReport && report.error && <Alert tone="error">{report.error.message}</Alert>}
      {hasReport && report.data?.consistency && comparing && !running && <Comparison key={report.data.started_at} report={report.data} />}
      {hasReport && report.data && !report.data.consistency && !comparing && !running && (
        <div className="card p-4">
          <Report rep={report.data} />
        </div>
      )}
      <ExportFolderPicker
        open={picker}
        initial={path}
        title={t("tools.folderToCheck")}
        kind="check"
        onPick={(p) => {
          setPath(p);
          setPicker(false);
        }}
        onCancel={() => setPicker(false)}
      />
    </div>
  );
}

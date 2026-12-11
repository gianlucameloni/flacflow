import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { BackupInfo } from "../api/types";
import { formatBytes } from "../grid/tags";
import { useFormGuard } from "../hooks/useUnsaved";
import { fmtDateTime } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Spinner } from "./ui/Spinner";
import { RestoreDefault } from "./SettingsShell";
import { useT } from "../i18n";

/** the retention a fresh installation starts with */
const DEFAULT_KEEP = 7;
const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Impostazioni › Backup (DESIGN 14.12): schedule, retention, list of backups, manual run. */
export function BackupSettingsPanel({ onOpenImport }: { onOpenImport: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["backup"],
    queryFn: api.backup,
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });
  const [enabled, setEnabled] = useState(true);
  const [time, setTime] = useState("03:30");
  const [keep, setKeep] = useState("7");
  const [secrets, setSecrets] = useState(false);
  const [del, setDel] = useState<BackupInfo | null>(null);
  const d = q.data;

  useEffect(() => {
    if (d) {
      setEnabled(d.backup_enabled);
      setTime(d.backup_time);
      setKeep(String(d.backup_keep));
      setSecrets(d.backup_include_secrets);
    }
  }, [d?.backup_enabled, d?.backup_time, d?.backup_keep, d?.backup_include_secrets]); // eslint-disable-line react-hooks/exhaustive-deps

  const keepNum = /^\d+$/.test(keep.trim()) ? Number(keep.trim()) : NaN;
  const keepOk = Number.isInteger(keepNum) && keepNum >= 1 && keepNum <= 1000;
  const timeOk = /^([01]?\d|2[0-3]):[0-5]\d$/.test(time.trim());
  const refresh = () => void qc.invalidateQueries({ queryKey: ["backup"] });

  const save = useMutation({
    mutationFn: () =>
      api.putBackupSettings({ backup_enabled: enabled, backup_time: time.trim(), backup_keep: keepNum, backup_include_secrets: secrets }),
    onSuccess: () => {
      toast(t("settings.backupSettingsSaved"));
      refresh();
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const run = useMutation({
    mutationFn: api.runBackup,
    onSuccess: () => (toast(t("settings.backupCompleted")), refresh()),
    onError: (e) => (toast(errMsg(e), "error"), refresh()),
  });
  const remove = useMutation({
    mutationFn: (name: string) => api.deleteBackup(name),
    onSuccess: () => (setDel(null), toast(t("settings.backupDeleted")), refresh()),
    onError: (e) => (setDel(null), toast(errMsg(e), "error")),
  });

  const dirty = !!d && (enabled !== d.backup_enabled || time.trim() !== d.backup_time || (keepOk && keepNum !== d.backup_keep) || secrets !== d.backup_include_secrets);
  useFormGuard({
    id: "backup",
    label: t("settings.backupSettings"),
    dirty,
    saving: save.isPending,
    valid: timeOk && keepOk,
    save: () => save.mutateAsync(),
    discard: () => {
      if (!d) return;
      setEnabled(d.backup_enabled);
      setTime(d.backup_time);
      setKeep(String(d.backup_keep));
      setSecrets(d.backup_include_secrets);
    },
  });

  if (q.error) return <Alert tone="error">{q.error.message}</Alert>;
  if (!d)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  const running = d.running || run.isPending;
  return (
    <div className="space-y-4" data-testid="backup-settings">
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">{t("settings.configurationBackup")}</h2>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          {t.rich("settings.backupIntro", { dir: <code>{d.directory}</code> })}
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} data-testid="backup-enabled" />
          {t("settings.automaticDailyBackup")}
        </label>
        <div className="flex flex-wrap items-start gap-3">
          <Field label={t("settings.timeContainerTime")} hint={timeOk ? undefined : t("settings.formatHhMm")}>
            <input className="input w-28" type="time" value={time} disabled={!enabled} onChange={(e) => setTime(e.target.value)} aria-label={t("settings.backupTime")} />
          </Field>
          <Field label={t("settings.backupsToKeep")} hint={keepOk ? t("settings.theOthersAre") : t("settings.from1To")}>
            <div className="flex items-center gap-2">
              <input className="input w-24" inputMode="numeric" value={keep} onChange={(e) => setKeep(e.target.value)} aria-label={t("settings.backupsToKeep")} />
              <RestoreDefault onClick={() => setKeep(String(DEFAULT_KEEP))} disabled={keepNum === DEFAULT_KEEP} testId="backup-keep-default" />
            </div>
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={secrets} onChange={(e) => setSecrets(e.target.checked)} data-testid="backup-secrets" />
          {t("settings.includeSecretsIn")}
        </label>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          {t("settings.appliesToThe")}
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <Button disabled={running} onClick={() => run.mutate()} data-testid="backup-run">
            {running ? t("settings.backingUp") : t("settings.backUpNow")}
          </Button>
          <span className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="backup-next">
            {d.next_run ? t("settings.nextBackup", { when: fmtDateTime(d.next_run) }) : t("settings.automaticBackupOff")}
          </span>
        </div>
        {d.last &&
          (d.last.ok ? (
            <p className="text-sm text-zinc-600 dark:text-zinc-400" data-testid="backup-last">
              {t("settings.lastBackupOk", { when: fmtDateTime(d.last.at), trigger: d.last.trigger === "scheduled" ? t("settings.scheduled") : t("settings.manual") })}
            </p>
          ) : (
            <Alert tone="error" data-testid="backup-last">
              {t("settings.lastBackupFailed", { when: fmtDateTime(d.last.at), error: t.msg(d.last.error) })}
            </Alert>
          ))}
      </div>

      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">{t("settings.availableBackups")}</h2>
        {d.backups.length === 0 ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.noBackupsYet")}</p>
        ) : (
          <ul className="divide-y divide-zinc-200 text-sm dark:divide-zinc-700" data-testid="backup-list">
            {d.backups.map((b) => (
              <li key={b.name} className="flex flex-wrap items-center gap-3 py-2">
                <span className="min-w-40 font-medium">{fmtDateTime(b.created)}</span>
                <span className="text-zinc-500 dark:text-zinc-400">{formatBytes(b.size)}</span>
                <span className="ml-auto flex flex-wrap items-center gap-2">
                  {b.files.json != null && (
                    <a className="btn" href={`api/backup/${b.name}/json`} download>
                      <Download size={14} aria-hidden /> {t("settings.settingsJson")}
                    </a>
                  )}
                  {b.files.db != null && (
                    <a className="btn" href={`api/backup/${b.name}/db`} download>
                      <Download size={14} aria-hidden /> {t("settings.database")}
                    </a>
                  )}
                  <Button variant="danger-ghost" iconOnly icon={Trash2} label={t("settings.deleteBackupOf", { when: fmtDateTime(b.created) })} onClick={() => setDel(b)} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">{t("settings.restore")}</h2>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          {t.rich("settings.restoreHelp", {
            link: (
              <button type="button" className="link" onClick={onOpenImport}>
                {t("settings.importExport")}
              </button>
            ),
            db: <code>flacflow.db</code>,
            wal: <code>-wal</code>,
            shm: <code>-shm</code>,
          })}
        </p>
      </div>

      <ConfirmDialog
        open={!!del}
        title={t("settings.deleteThisBackup")}
        message={del ? t("settings.backupDeleteMessage", { when: fmtDateTime(del.created) }) : ""}
        confirmLabel={t("settings.deleteBackup")}
        danger
        busy={remove.isPending}
        onConfirm={() => del && remove.mutate(del.name)}
        onCancel={() => setDel(null)}
      />
    </div>
  );
}

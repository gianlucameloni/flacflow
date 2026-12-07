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

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Impostazioni › Backup (DESIGN 14.12): schedule, retention, list of backups, manual run. */
export function BackupSettingsPanel({ onOpenImport }: { onOpenImport: () => void }) {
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
      toast("Impostazioni del backup salvate");
      refresh();
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const run = useMutation({
    mutationFn: api.runBackup,
    onSuccess: () => (toast("Backup eseguito"), refresh()),
    onError: (e) => (toast(errMsg(e), "error"), refresh()),
  });
  const remove = useMutation({
    mutationFn: (name: string) => api.deleteBackup(name),
    onSuccess: () => (setDel(null), toast("Backup eliminato"), refresh()),
    onError: (e) => (setDel(null), toast(errMsg(e), "error")),
  });

  const dirty = !!d && (enabled !== d.backup_enabled || time.trim() !== d.backup_time || (keepOk && keepNum !== d.backup_keep) || secrets !== d.backup_include_secrets);
  useFormGuard({
    id: "backup",
    label: "Impostazioni del backup",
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
        <Spinner /> Caricamento…
      </p>
    );
  const running = d.running || run.isPending;
  return (
    <div className="space-y-4" data-testid="backup-settings">
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">Backup della configurazione</h2>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          Ogni backup è una copia coerente del database (impostazioni, provider, storico, workspace corrente) più il file JSON delle impostazioni, salvati in <code>{d.directory}</code>.
          Il backup non blocca gli altri lavori.
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} data-testid="backup-enabled" />
          Backup giornaliero automatico
        </label>
        <div className="flex flex-wrap items-start gap-3">
          <Field label="Orario (fuso del container)" hint={timeOk ? undefined : "Formato HH:MM"}>
            <input className="input w-28" type="time" value={time} disabled={!enabled} onChange={(e) => setTime(e.target.value)} aria-label="Orario del backup" />
          </Field>
          <Field label="Backup da conservare" hint={keepOk ? "Gli altri vengono eliminati dopo ogni backup." : "Da 1 a 1000"}>
            <input className="input w-24" inputMode="numeric" value={keep} onChange={(e) => setKeep(e.target.value)} aria-label="Backup da conservare" />
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={secrets} onChange={(e) => setSecrets(e.target.checked)} data-testid="backup-secrets" />
          Includi i segreti nel backup
        </label>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          Vale solo per il file JSON. La copia del database contiene comunque i segreti (token delle notifiche, intestazioni dei webhook, password e chiavi dei media server): conserva la cartella dei backup con la stessa cura del database.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" disabled={!dirty || !timeOk || !keepOk || save.isPending} onClick={() => save.mutate()}>
            Salva
          </Button>
          <Button disabled={running} onClick={() => run.mutate()} data-testid="backup-run">
            {running ? "Backup in corso…" : "Esegui backup ora"}
          </Button>
          <span className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="backup-next">
            {d.next_run ? `Prossimo backup: ${fmtDateTime(d.next_run)}` : "Backup automatico spento"}
          </span>
        </div>
        {d.last &&
          (d.last.ok ? (
            <p className="text-sm text-zinc-600 dark:text-zinc-400" data-testid="backup-last">
              Ultimo backup: {fmtDateTime(d.last.at)} ({d.last.trigger === "scheduled" ? "pianificato" : "manuale"}), riuscito.
            </p>
          ) : (
            <Alert tone="error" data-testid="backup-last">
              Ultimo backup non riuscito ({fmtDateTime(d.last.at)}): {d.last.error}
            </Alert>
          ))}
      </div>

      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">Backup disponibili</h2>
        {d.backups.length === 0 ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">Nessun backup ancora.</p>
        ) : (
          <ul className="divide-y divide-zinc-200 text-sm dark:divide-zinc-700" data-testid="backup-list">
            {d.backups.map((b) => (
              <li key={b.name} className="flex flex-wrap items-center gap-3 py-2">
                <span className="min-w-40 font-medium">{fmtDateTime(b.created)}</span>
                <span className="text-zinc-500 dark:text-zinc-400">{formatBytes(b.size)}</span>
                <span className="ml-auto flex flex-wrap items-center gap-2">
                  {b.files.json != null && (
                    <a className="btn" href={`api/backup/${b.name}/json`} download>
                      <Download size={14} aria-hidden /> Impostazioni (JSON)
                    </a>
                  )}
                  {b.files.db != null && (
                    <a className="btn" href={`api/backup/${b.name}/db`} download>
                      <Download size={14} aria-hidden /> Database
                    </a>
                  )}
                  <Button variant="danger-ghost" iconOnly icon={Trash2} label={`Elimina il backup del ${fmtDateTime(b.created)}`} onClick={() => setDel(b)} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">Ripristino</h2>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          Per ripristinare solo le impostazioni, scarica il JSON di un backup e importalo da{" "}
          <button type="button" className="link" onClick={onOpenImport}>
            Importa / esporta
          </button>
          . Per ripristinare il database serve una procedura manuale (fermare il container, sostituire <code>flacflow.db</code>, eliminare <code>-wal</code> e <code>-shm</code>, riavviare): è descritta nel README.
        </p>
      </div>

      <ConfirmDialog
        open={!!del}
        title="Eliminare questo backup?"
        message={del ? `Il backup del ${fmtDateTime(del.created)} (database e JSON) viene eliminato dal disco.` : ""}
        confirmLabel="Elimina backup"
        danger
        busy={remove.isPending}
        onConfirm={() => del && remove.mutate(del.name)}
        onCancel={() => setDel(null)}
      />
    </div>
  );
}

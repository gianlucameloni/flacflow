import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Archive, ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CleanupReport } from "../api/types";
import { fmtSize, plural } from "../lib";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";

type Mode = "keep" | "archive" | "delete";
const LABEL: Record<Mode, string> = { keep: "Rimuovi dal workspace", archive: "Archivia originali", delete: "Elimina sorgenti e rimuovi" };

/** Settings remembers its last tab: land on «Generali», where the archive folder is chosen. */
function openGeneralSettings() {
  try {
    localStorage.setItem("flacflow.settingsTab", JSON.stringify("general"));
  } catch {
    /* ignore */
  }
}

export function CleanupDialog({
  runId,
  open,
  onClose,
  onDone,
}: {
  runId: number;
  open: boolean;
  onClose: () => void;
  onDone: (r: CleanupReport) => void;
}) {
  const qc = useQueryClient();
  const [mode, setMode] = useState<Mode>("keep");
  const [confirm, setConfirm] = useState("");
  const [includeUnverified, setIncludeUnverified] = useState(false);
  const [allowNoFlac, setAllowNoFlac] = useState(false);
  const [defaulted, setDefaulted] = useState(false);
  useEffect(() => {
    if (open) {
      setDefaulted(false);
      setMode("keep");
      setConfirm("");
      setIncludeUnverified(false);
      setAllowNoFlac(false);
    }
  }, [open]);
  const preview = useQuery({
    queryKey: ["cleanup-preview", runId, includeUnverified],
    queryFn: () => api.cleanupPreview(runId, includeUnverified),
    enabled: open,
  });
  const p = preview.data;
  // archive is preselected when an archive folder is configured (DESIGN 12.7)
  useEffect(() => {
    if (open && p && !defaulted) {
      setDefaulted(true);
      if (p.archive.allowed) setMode("archive");
    }
  }, [open, p, defaulted]);
  const run = useMutation({
    mutationFn: () =>
      api.cleanup(runId, mode, {
        confirm_count: mode === "delete" ? Number(confirm) : undefined,
        include_unverified: includeUnverified,
        allow_delete_without_flac: allowNoFlac,
      }),
    onSuccess: (r) => {
      // the run (and its cleanup preview) may be gone with the workspace: do not ask for them again
      const gone = r.workspace_closed;
      void qc.invalidateQueries({ predicate: (q) => !(gone && q.queryKey[0] === "export-run") && q.queryKey[0] !== "cleanup-preview" });
      onDone(r);
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
  const needNoFlacOk = mode === "delete" && p !== undefined && !p.has_flac;
  const confirmOk =
    mode !== "delete" || (p !== undefined && confirm.trim() === String(p.file_count) && (!needNoFlacOk || allowNoFlac));
  const nothing =
    !p || (mode === "keep" ? p.keep_album_count === 0 : mode === "archive" ? !p.archive.allowed : p.album_ids.length === 0);
  const opt = (v: Mode, title: string, desc: React.ReactNode, disabled = false) => (
    <label
      className={`flex gap-3 rounded-md border p-3 text-sm ${disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"} ${
        mode === v
          ? v === "delete"
            ? "border-red-500 bg-red-50 dark:border-red-700 dark:bg-red-950/40"
            : "border-indigo-500 bg-indigo-50 dark:border-indigo-500 dark:bg-indigo-950/40"
          : "border-zinc-200 dark:border-zinc-700"
      }`}
    >
      <input type="radio" name="cleanup-mode" checked={mode === v} disabled={disabled} onChange={() => setMode(v)} />
      <span>
        <span className="block font-medium">{title}</span>
        <span className="text-zinc-500 dark:text-zinc-400">{desc}</span>
      </span>
    </label>
  );
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Pulisci workspace"
      subtitle="Dopo l'export: togli gli album esportati dal workspace e decidi cosa fare dei file sorgente."
      size="md"
      busy={run.isPending}
      testId="cleanup-dialog"
      footer={
        <>
          <Button onClick={onClose} disabled={run.isPending}>
            Annulla
          </Button>
          <Button variant={mode === "delete" ? "danger" : "primary"} disabled={nothing || !confirmOk || run.isPending} onClick={() => run.mutate()}>
            {LABEL[mode]}
          </Button>
        </>
      }
    >
      {!p ? (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400"><Spinner /> Caricamento…</p>
      ) : (
        <>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            {mode === "keep"
              ? `${plural(p.keep_album_count, "album esportato verrà tolto", "album esportati verranno tolti")} dal workspace.`
              : mode === "archive"
                ? `${plural(p.archive.album_ids.length, "album", "album")} (${plural(p.archive.track_count, "traccia", "tracce")}) esportati e verificati verranno tolti dal workspace e i loro file sorgente spostati nell'archivio, senza modificarli.`
                : `${plural(p.album_ids.length, "album", "album")} (${plural(p.track_count, "traccia", "tracce")}) esportati e verificati verranno tolti dal workspace e i loro file sorgente eliminati.`}
          </p>
          {p.zip && (
            <div className="rounded-md border border-sky-300 bg-sky-50 p-2 text-xs dark:border-sky-800 dark:bg-sky-950/40" data-testid="cleanup-zip">
              <div className="font-medium">
                <Archive size={13} aria-hidden className="mr-1 inline" /> La sorgente è uno ZIP: <span className="break-all font-mono">{p.zip.rel}</span> ({fmtSize(p.zip.size)})
              </div>
              <p className="mt-1">
                L&apos;originale è lo ZIP, non i file estratti: «{LABEL.archive}» e «{LABEL.delete}» agiscono sullo <strong>ZIP</strong> ({plural(p.zip.inner_files, "file al suo interno", "file al suo interno")}), che è
                indivisibile e quindi richiede che tutti gli album al suo interno ({p.zip.albums}) siano esportati e verificati. Le copie estratte vengono sempre rimosse a fine lavoro.
              </p>
              {p.zip.reason && <p className="mt-1 font-medium text-amber-700 dark:text-amber-400" data-testid="cleanup-zip-reason">{p.zip.reason}</p>}
            </div>
          )}
          {p.blocked.length > 0 && (
            <div className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-blocked">
              <div className="font-medium">Non toccati da «{LABEL[mode === "keep" ? "delete" : mode]}»:</div>
              <ul className="list-disc pl-4">
                {p.blocked.map((b) => (
                  <li key={b.album_id}>
                    {b.name}: {b.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {p.unverified.length > 0 && (
            <div className="rounded-md border border-red-300 bg-red-50 p-2 text-xs dark:border-red-900 dark:bg-red-950/40" data-testid="cleanup-unverified">
              <div className="font-medium">
                File già presenti a destinazione (saltati) e non verificabili: gli album possono solo essere lasciati, a meno di includerli esplicitamente.
              </div>
              <ul className="list-disc pl-4">
                {p.unverified.map((u) => (
                  <li key={u.album_id}>
                    {u.name}: {u.reason}
                  </li>
                ))}
              </ul>
              <label className="mt-1 flex items-center gap-2">
                <input type="checkbox" checked={includeUnverified} onChange={(e) => setIncludeUnverified(e.target.checked)} />
                Includi comunque questi album in «Archivia originali» e «Elimina sorgenti e rimuovi» (me ne assumo il rischio)
              </label>
            </div>
          )}
          {p.errors.map((e) => (
            <p key={e} className="text-sm text-red-700 dark:text-red-400">
              {e}
            </p>
          ))}
          <div className="space-y-2">
            {opt("keep", LABEL.keep, "Gli album vengono solo tolti dal workspace; i file sorgente non vengono modificati.")}
            {opt(
              "archive",
              LABEL.archive,
              p.archive.configured ? (
                <>
                  {p.zip ? "Sposta lo ZIP sorgente in" : "Sposta le cartelle sorgente degli album esportati in"} <span className="break-all font-mono">{p.archive.archive_dir}</span>, senza
                  modificarle, e li toglie dal workspace.
                  {p.archive.error && <span className="block text-red-700 dark:text-red-400">{p.archive.error}</span>}
                  {!p.archive.allowed && !p.archive.error && <span className="block">Non disponibile: nessun album idoneo.</span>}
                </>
              ) : (
                <>
                  Non disponibile: {p.archive.roots_configured ? "nessuna cartella d'archivio scelta" : "nessuna radice d'archivio configurata"}.{" "}
                  <Link to="/settings" className="link" onClick={openGeneralSettings} data-testid="cleanup-archive-settings">
                    Impostazioni → Generali
                  </Link>
                </>
              ),
              !p.archive.allowed,
            )}
            {opt(
              "delete",
              LABEL.delete,
              p.delete_allowed
                ? p.zip
                  ? "Elimina definitivamente lo ZIP sorgente (con tutto ciò che contiene) e chiude il workspace."
                  : "Elimina definitivamente i file sorgente degli album esportati e li toglie dal workspace."
                : "Non disponibile: nessun album eliminabile.",
              !p.delete_allowed,
            )}
          </div>
          {p.forced_albums.length > 0 && (
            <div className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-forced">
              <div className="font-medium">
                Album con tracce forzate (sorgente corrotta): i file sorgente si possono lasciare o archiviare, «Elimina sorgenti e rimuovi» non li riguarda.
              </div>
              <ul className="list-disc pl-4">
                {p.forced_albums.map((f) => (
                  <li key={f.album_id}>{f.name}</li>
                ))}
              </ul>
            </div>
          )}
          {mode === "archive" && p.archive.allowed && (
            <div className="space-y-1 rounded-md bg-zinc-100 p-2 text-xs dark:bg-zinc-800" data-testid="cleanup-detail">
              <div className="font-medium">Destinazione ({p.archive.moves.length}):</div>
              <ul className="max-h-60 space-y-1.5 overflow-auto" data-testid="archive-moves">
                {p.archive.moves.map((m) => (
                  <li key={m.from} className="min-w-0">
                    <div className="grid grid-cols-[1rem_minmax(0,1fr)] items-center gap-x-1">
                      <span aria-hidden />
                      <span className="truncate font-mono" title={m.from}>{m.from}</span>
                      <ArrowRight size={12} aria-label="spostato in" className="text-zinc-500 dark:text-zinc-400" />
                      <span className="truncate font-mono text-indigo-700 dark:text-indigo-300" title={m.to}>
                        {p.archive.archive_dir && m.to.startsWith(p.archive.archive_dir) ? `…${m.to.slice(p.archive.archive_dir.length)}` : m.to}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
              {p.archive.left.length > 0 && (
                <div className="text-amber-700 dark:text-amber-400">
                  Restano {p.archive.left.length} file audio non esportati: <span className="font-mono">{p.archive.left.join(", ")}</span>
                </div>
              )}
              {p.archive.extra_files.length > 0 && (
                <div data-testid="cleanup-extra">
                  Altri file (non FLAC) che verranno archiviati con le cartelle: <span className="font-mono">{p.archive.extra_files.join(", ")}</span>
                  {p.archive.extra_files_more > 0 && ` +${p.archive.extra_files_more}`}
                </div>
              )}
              <div>
                File coinvolti: <strong>{p.archive.file_count}</strong>. Se il nome esiste già nell&apos;archivio si aggiunge «(2)»; non si sovrascrive mai nulla.
              </div>
            </div>
          )}
          {mode === "delete" && (
            <div className="rounded-md bg-zinc-100 p-2 text-xs dark:bg-zinc-800" data-testid="cleanup-detail">
              {p.whole_folders.length > 0 && (
                <div>
                  Cartelle intere ({p.whole_folders.length}): <span className="font-mono">{p.whole_folders.join(", ")}</span>
                </div>
              )}
              {p.files.length > 0 && <div>File singoli (album parziali): {p.files.length}</div>}
              {p.left.length > 0 && (
                <div className="text-amber-700 dark:text-amber-400">
                  Restano {p.left.length} file audio non esportati: <span className="font-mono">{p.left.join(", ")}</span>
                </div>
              )}
              {p.extra_files.length > 0 && (
                <div data-testid="cleanup-extra">
                  Altri file (non FLAC) che verranno eliminati con le cartelle:{" "}
                  <span className="font-mono">{p.extra_files.join(", ")}</span>
                  {p.extra_files_more > 0 && ` +${p.extra_files_more}`}
                </div>
              )}
              <div>
                File coinvolti: <strong>{p.file_count}</strong>
              </div>
            </div>
          )}
          {mode === "delete" && (
            <div className="rounded-md border border-red-300 bg-red-50 p-3 text-sm dark:border-red-900 dark:bg-red-950/40">
              <label className="block">
                Conferma: digita il numero di file che verranno eliminati (<strong>{p.file_count}</strong>)
                <input
                  className="input mt-1 block w-32 !border-red-300 dark:!border-red-800"
                  inputMode="numeric"
                  value={confirm}
                  aria-label="Numero di file da eliminare"
                  onChange={(e) => setConfirm(e.target.value)}
                />
              </label>
              {!p.has_flac && (
                <label className="mt-3 flex items-start gap-2" data-testid="cleanup-noflac">
                  <input type="checkbox" checked={allowNoFlac} onChange={(e) => setAllowNoFlac(e.target.checked)} className="mt-1" />
                  <span className="font-medium text-red-700 dark:text-red-400">
                    Questo export contiene solo MP3: eliminando i sorgenti perdi gli unici FLAC. Confermo di voler eliminare comunque.
                  </span>
                </label>
              )}
            </div>
          )}
        </>
      )}
    </Dialog>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { CleanupReport } from "../api/types";
import { toast } from "./Toast";

type Mode = "keep" | "delete";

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
  const ref = useRef<HTMLDialogElement>(null);
  const qc = useQueryClient();
  const [mode, setMode] = useState<Mode>("keep");
  const [confirm, setConfirm] = useState("");
  const [includeUnverified, setIncludeUnverified] = useState(false);
  const [allowNoFlac, setAllowNoFlac] = useState(false);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      setMode("keep");
      setConfirm("");
      setIncludeUnverified(false);
      setAllowNoFlac(false);
    }
    if (!open && d.open) d.close();
  }, [open]);
  const preview = useQuery({
    queryKey: ["cleanup-preview", runId, includeUnverified],
    queryFn: () => api.cleanupPreview(runId, includeUnverified),
    enabled: open,
  });
  const p = preview.data;
  const run = useMutation({
    mutationFn: () =>
      api.cleanup(runId, mode, {
        confirm_count: mode === "delete" ? Number(confirm) : undefined,
        include_unverified: includeUnverified,
        allow_delete_without_flac: allowNoFlac,
      }),
    onSuccess: (r) => {
      void qc.invalidateQueries();
      onDone(r);
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
  const needNoFlacOk = mode === "delete" && p !== undefined && !p.has_flac;
  const confirmOk =
    mode !== "delete" || (p !== undefined && confirm.trim() === String(p.file_count) && (!needNoFlacOk || allowNoFlac));
  const nothing = !p || (mode === "keep" ? p.keep_album_count === 0 : p.album_ids.length === 0);
  const opt = (v: Mode, title: string, desc: string, disabled = false) => (
    <label className={`flex gap-3 rounded-md border p-3 text-sm ${disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"} ${mode === v ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-950/40" : "border-zinc-200 dark:border-zinc-700"}`}>
      <input type="radio" name="cleanup-mode" checked={mode === v} disabled={disabled} onChange={() => setMode(v)} />
      <span>
        <span className="block font-medium">{title}</span>
        <span className="text-zinc-500">{desc}</span>
      </span>
    </label>
  );
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-label="Pulisci workspace"
      className="m-auto w-full max-w-xl rounded-lg border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
    >
      <div className="space-y-3 p-5">
        <h2 className="text-lg font-semibold">Pulisci workspace</h2>
        {!p ? (
          <p className="text-sm text-zinc-500">Caricamento…</p>
        ) : (
          <>
            <p className="text-sm text-zinc-600 dark:text-zinc-400">
              {mode === "keep"
                ? `${p.keep_album_count} album esportati verranno tolti dal workspace.`
                : `${p.album_ids.length} album (${p.track_count} tracce) esportati e verificati verranno tolti dal workspace.`}
            </p>
            {p.blocked.length > 0 && (
              <div className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-blocked">
                <div className="font-medium">Non toccati da «Elimina»:</div>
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
                  File già presenti a destinazione (saltati) e non verificabili: gli album possono solo essere lasciati.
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
                  Includi comunque questi album in «Elimina» (me ne assumo il rischio)
                </label>
              </div>
            )}
            {p.errors.map((e) => (
              <p key={e} className="text-sm text-red-600">
                {e}
              </p>
            ))}
            <div className="space-y-2">
              {opt("keep", "Lascia i file sorgente", "Gli album vengono solo dimenticati dal workspace; /source non viene modificato.")}
              {opt(
                "delete",
                "Elimina",
                p.delete_allowed
                  ? "Elimina definitivamente i file sorgente degli album esportati."
                  : "Non disponibile: nessun album eliminabile.",
                !p.delete_allowed,
              )}
            </div>
            {p.forced_albums.length > 0 && (
              <div className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-forced">
                <div className="font-medium">
                  Album con tracce forzate (sorgente corrotta): i file sorgente si possono solo lasciare, «Elimina» non li riguarda.
                </div>
                <ul className="list-disc pl-4">
                  {p.forced_albums.map((f) => (
                    <li key={f.album_id}>{f.name}</li>
                  ))}
                </ul>
              </div>
            )}
            {mode !== "keep" && (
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
                    className="mt-1 block w-32 rounded-md border border-red-300 bg-white px-2 py-1 dark:bg-zinc-950"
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
        <div className="flex justify-end gap-2 pt-2">
          <button className="btn" onClick={onClose}>
            Annulla
          </button>
          <button
            className={`btn ${mode === "delete" ? "btn-danger" : "btn-primary"}`}
            disabled={nothing || !confirmOk || run.isPending}
            onClick={() => run.mutate()}
          >
            {mode === "keep" ? "Pulisci" : "Elimina e pulisci"}
          </button>
        </div>
      </div>
    </dialog>
  );
}

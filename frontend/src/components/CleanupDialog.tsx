import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { CleanupReport } from "../api/types";
import { toast } from "./Toast";

type Mode = "keep" | "move" | "delete";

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
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      setMode("keep");
      setConfirm("");
    }
    if (!open && d.open) d.close();
  }, [open]);
  const preview = useQuery({ queryKey: ["cleanup-preview", runId], queryFn: () => api.cleanupPreview(runId), enabled: open });
  const settings = useQuery({ queryKey: ["export-settings"], queryFn: api.exportSettings, enabled: open });
  const p = preview.data;
  const run = useMutation({
    mutationFn: () => api.cleanup(runId, mode, mode === "delete" ? Number(confirm) : undefined),
    onSuccess: (r) => {
      void qc.invalidateQueries();
      onDone(r);
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
  const confirmOk = mode !== "delete" || (p !== undefined && confirm.trim() === String(p.file_count));
  const nothing = !p || p.album_ids.length === 0;
  const opt = (v: Mode, title: string, desc: string) => (
    <label className={`flex cursor-pointer gap-3 rounded-md border p-3 text-sm ${mode === v ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-950/40" : "border-zinc-200 dark:border-zinc-700"}`}>
      <input type="radio" name="cleanup-mode" checked={mode === v} onChange={() => setMode(v)} />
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
              {p.album_ids.length} album ({p.track_count} tracce) esportati con successo verranno tolti dal workspace.
              {p.blocked.length > 0 && ` ${p.blocked.length} album con file non esportati restano nel workspace e non vengono toccati.`}
            </p>
            {p.errors.map((e) => (
              <p key={e} className="text-sm text-red-600">
                {e}
              </p>
            ))}
            <div className="space-y-2">
              {opt("keep", "Lascia i file sorgente", "Gli album vengono solo dimenticati dal workspace; /source non viene modificato.")}
              {opt("move", `Sposta in «${p.processed_dir}»`, `Struttura relativa al workspace mantenuta in ${settings.data?.source_name ?? "source"}/${p.processed_dir}; nessuna sovrascrittura.`)}
              {opt("delete", "Elimina", "Elimina definitivamente i file sorgente degli album esportati.")}
            </div>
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
            {mode === "keep" ? "Pulisci" : mode === "move" ? "Sposta e pulisci" : "Elimina e pulisci"}
          </button>
        </div>
      </div>
    </dialog>
  );
}

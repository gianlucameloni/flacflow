import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { inputCls } from "./SelectField";

/** Modal folder picker limited to the allowed export roots (with "new folder"). */
export function ExportFolderPicker({
  open,
  initial,
  title,
  onPick,
  onCancel,
}: {
  open: boolean;
  initial: string;
  title: string;
  onPick: (path: string) => void;
  onCancel: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const qc = useQueryClient();
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      setPath(initial);
      setName("");
    }
    if (!open && d.open) d.close();
  }, [open, initial]);
  const q = useQuery({
    queryKey: ["export-folders", path],
    queryFn: () => api.exportFolders(path),
    enabled: open,
    retry: false,
  });
  // an initial path that does not exist (yet) falls back to the list of the roots
  useEffect(() => {
    if (open && q.error && path !== "") setPath("");
  }, [open, q.error, path]);
  const create = useMutation({
    mutationFn: () => api.createExportFolder(path, name.trim()),
    onSuccess: (r) => {
      setName("");
      void qc.invalidateQueries({ queryKey: ["export-folders"] });
      setPath(r.path);
    },
  });
  const data = q.data;
  const atRoots = path === "";
  return (
    <dialog
      ref={ref}
      onClose={onCancel}
      data-testid="folder-picker"
      className="m-auto w-full max-w-xl rounded-lg border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
    >
      <div className="space-y-3 p-5">
        <h2 className="text-lg font-semibold">{title}</h2>
        <p className="break-all font-mono text-xs text-zinc-500" data-testid="picker-path">
          {atRoots ? "Radici di export consentite" : data?.path ?? path}
        </p>
        {q.error && path === "" && <p className="text-sm text-red-600">{q.error.message}</p>}
        <ul className="max-h-64 divide-y divide-zinc-100 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
          {!atRoots && (
            <li>
              <button
                className="w-full px-3 py-1.5 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60"
                onClick={() => setPath(data?.parent ?? "")}
              >
                <span aria-hidden>↩</span> {data?.is_root ? "Tutte le radici" : "Su di un livello"}
              </button>
            </li>
          )}
          {(data?.entries ?? []).map((e) => (
            <li key={e.path}>
              <button
                className="w-full px-3 py-1.5 text-left text-sm hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-50 dark:hover:bg-zinc-800/60"
                disabled={!!e.blocked}
                title={e.blocked ?? ""}
                onClick={() => setPath(e.path)}
              >
                <span aria-hidden>📁</span> <span className={e.is_root ? "font-mono" : ""}>{e.name}</span>
                {e.blocked && <span className="ml-2 text-xs text-red-600">non utilizzabile</span>}
              </button>
            </li>
          ))}
          {data && data.entries.length === 0 && <li className="px-3 py-2 text-sm text-zinc-500">Nessuna sottocartella.</li>}
        </ul>
        {!atRoots && (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim()) create.mutate();
            }}
          >
            <input className={inputCls} placeholder="Nuova cartella…" aria-label="Nome nuova cartella" value={name} onChange={(e) => setName(e.target.value)} />
            <button className="btn" type="submit" disabled={!name.trim() || create.isPending}>
              Crea
            </button>
          </form>
        )}
        {create.error && <p className="text-sm text-red-600">{create.error.message}</p>}
        {data?.blocked && <p className="text-sm text-red-600">{data.blocked}</p>}
        <div className="flex justify-end gap-2 pt-2">
          <button className="btn" onClick={onCancel}>
            Annulla
          </button>
          <button className="btn btn-primary" disabled={atRoots || !data || !!data.blocked} onClick={() => data && onPick(data.path)}>
            Scegli questa cartella
          </button>
        </div>
      </div>
    </dialog>
  );
}

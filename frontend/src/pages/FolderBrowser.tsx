import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { fmtDateTime, fmtDay } from "../lib";

function ExportedBadge({ info }: { info: { last_at: string; exported: number; total: number } | null }) {
  if (!info) return null;
  const full = info.exported >= info.total;
  return (
    <span
      data-testid="exported-badge"
      title={`Ultimo export: ${fmtDateTime(info.last_at)}`}
      className={`inline-flex items-center rounded-full px-2 py-0.5 align-middle text-xs leading-4 whitespace-nowrap ${full ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300" : "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300"}`}
    >
      {full ? `esportato il ${fmtDay(info.last_at)}` : `parzialmente (${info.exported}/${info.total})`}
    </span>
  );
}

export function FolderBrowser() {
  const [path, setPath] = useState("");
  const qc = useQueryClient();
  const browse = useQuery({ queryKey: ["browse", path], queryFn: () => api.browse(path) });
  const open = useMutation({
    mutationFn: (p: string) => api.openWorkspace(p),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workspace"] }),
  });

  const crumbs = path ? path.split("/") : [];
  const data = browse.data;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Apri un workspace</h1>
        <p className="text-sm text-zinc-500">
          Scegli una sottocartella della sorgente: tutti i FLAC al suo interno verranno caricati. I file originali non vengono mai modificati.
        </p>
      </div>

      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-1 border-b border-zinc-200 px-4 py-2 text-sm dark:border-zinc-800">
          <button className="rounded px-1.5 py-0.5 font-medium hover:bg-zinc-100 dark:hover:bg-zinc-800" onClick={() => setPath("")}>
            Sorgente
          </button>
          {crumbs.map((c, i) => (
            <span key={i} className="flex items-center gap-1">
              <span className="text-zinc-400">/</span>
              <button
                className="rounded px-1.5 py-0.5 hover:bg-zinc-100 dark:hover:bg-zinc-800"
                onClick={() => setPath(crumbs.slice(0, i + 1).join("/"))}
              >
                {c}
              </button>
            </span>
          ))}
          <div className="ml-auto">
            <button
              className="btn btn-primary"
              disabled={open.isPending || !data || (data.entries.length === 0 && data.direct_flac_count === 0)}
              onClick={() => open.mutate(path)}
            >
              Apri come workspace
            </button>
          </div>
        </div>

        {browse.isLoading && <p className="p-4 text-sm text-zinc-500">Caricamento…</p>}
        {browse.error && <p className="p-4 text-sm text-red-600">{browse.error.message}</p>}
        {open.error && <p className="px-4 pt-3 text-sm text-red-600">{open.error.message}</p>}

        {data && (
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {path !== "" && (
              <li>
                <button
                  className="flex w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60"
                  onClick={() => setPath(data.parent ?? "")}
                >
                  <span aria-hidden>↩</span> Su di un livello
                </button>
              </li>
            )}
            {data.direct_flac_count > 0 && (
              <li className="px-4 py-2 text-sm text-zinc-500">
                Questa cartella contiene direttamente {data.direct_flac_count} file FLAC.
              </li>
            )}
            {data.entries.length === 0 && (
              <li className="px-4 py-6 text-center text-sm text-zinc-500">Nessuna sottocartella.</li>
            )}
            {data.entries.map((e) => (
              <li key={e.path} className="flex items-center gap-2 px-4 py-1.5 hover:bg-zinc-50 dark:hover:bg-zinc-800/60">
                <button className="flex flex-1 items-center gap-2 py-1 text-left text-sm" onClick={() => setPath(e.path)}>
                  <span aria-hidden>📁</span>
                  <span className="font-medium">{e.name}</span>
                  <span className="text-xs text-zinc-500">
                    {e.flac_count}
                    {e.capped ? "+" : ""} FLAC
                  </span>
                  <ExportedBadge info={e.exported} />
                </button>
                <button
                  className="btn"
                  disabled={open.isPending || e.flac_count === 0}
                  onClick={() => open.mutate(e.path)}
                >
                  Apri come workspace
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

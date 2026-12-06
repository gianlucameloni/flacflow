import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { HistoryRunInfo } from "../api/types";
import { fmtDateTime } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const fmtSize = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(".", ",")} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);

function RunFiles({ run }: { run: HistoryRunInfo }) {
  const [offset, setOffset] = useState(0);
  const q = useQuery({ queryKey: ["history-files", run.id, offset], queryFn: () => api.exportHistoryFiles(run.id, offset) });
  if (q.isLoading) return <p className="px-3 py-2 text-xs text-zinc-500">Caricamento…</p>;
  if (q.error) return <p className="px-3 py-2 text-xs text-red-600">{errMsg(q.error)}</p>;
  const d = q.data!;
  return (
    <div className="space-y-1 px-3 pb-3" data-testid="history-files">
      <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {d.files.map((f) => (
          <li key={f.id} className="flex flex-wrap items-baseline gap-2 px-2 py-1">
            <span className="rounded bg-zinc-200 px-1 uppercase dark:bg-zinc-700">{f.destination}</span>
            <span className="min-w-0 flex-1 break-all font-mono">
              {f.kind === "cover" && <span className="mr-1 font-sans text-zinc-500">(copertina)</span>}
              {f.dest_path}
            </span>
            <span className="text-zinc-500">{fmtSize(f.size)}</span>
            {f.status === "written" && <span className="badge" title="Verifica disattivata nel profilo">non verificato</span>}
            {f.removed_at ? (
              <span className="badge" title={`${fmtDateTime(f.removed_at)}`}>
                rimosso{f.removed_reason ? `: ${f.removed_reason}` : ""}
              </span>
            ) : (
              <span className="badge !bg-emerald-100 !text-emerald-800 dark:!bg-emerald-950 dark:!text-emerald-300">presente</span>
            )}
            <div className="w-full text-zinc-500">
              {f.album_artist && `${f.album_artist} — `}
              {f.album_title}
              {f.src_rel && <span className="ml-2 font-mono">{f.src_rel}</span>}
            </div>
          </li>
        ))}
      </ul>
      {d.total > 200 && (
        <div className="flex items-center gap-2 text-xs">
          <button className="btn !px-2 !py-0.5" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 200))}>
            ←
          </button>
          {offset + 1}–{Math.min(offset + 200, d.total)} di {d.total}
          <button className="btn !px-2 !py-0.5" disabled={offset + 200 >= d.total} onClick={() => setOffset(offset + 200)}>
            →
          </button>
        </div>
      )}
    </div>
  );
}

export function HistoryPanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["export-history"], queryFn: api.exportHistory });
  const [open, setOpen] = useState<number | null>(null);
  const [forget, setForget] = useState<HistoryRunInfo | "all" | null>(null);
  const done = () => {
    setForget(null);
    void qc.invalidateQueries({ queryKey: ["export-history"] });
    void qc.invalidateQueries({ queryKey: ["browse"] });
    void qc.invalidateQueries({ queryKey: ["albums"] });
  };
  const forgetRun = useMutation({
    mutationFn: (id: number) => api.forgetHistoryRun(id),
    onSuccess: () => (toast("Esecuzione dimenticata"), done()),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const forgetAll = useMutation({
    mutationFn: () => api.forgetHistoryAll(),
    onSuccess: () => (toast("Storico cancellato"), done()),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const runs = q.data?.runs ?? [];
  return (
    <div className="space-y-4" data-testid="history-panel">
      <div className="card space-y-2 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-lg font-semibold">Storico export</h2>
          <button className="btn btn-danger ml-auto" disabled={runs.length === 0} onClick={() => setForget("all")}>
            Dimentica tutto
          </button>
        </div>
        <p className="text-sm text-zinc-500">
          FlacFlow ricorda i file che ha scritto (e verificato) anche dopo la chiusura del workspace: serve per il segno «già esportato» e per
          riconoscere gli export precedenti quando un album cambia percorso. Dimenticare lo storico cancella solo queste voci: i file
          esportati non vengono mai toccati.
        </p>
      </div>
      {q.isLoading && <p className="text-sm text-zinc-500">Caricamento…</p>}
      {q.data && runs.length === 0 && <p className="card p-4 text-sm text-zinc-500">Nessun export registrato.</p>}
      {runs.length > 0 && (
        <ul className="card divide-y divide-zinc-100 dark:divide-zinc-800">
          {runs.map((r) => (
            <li key={r.id} data-testid="history-run">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2 text-sm">
                <button className="font-medium hover:underline" onClick={() => setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}>
                  {open === r.id ? "▾" : "▸"} {fmtDateTime(r.finished_at)}
                </button>
                <span className="font-mono text-xs text-zinc-500">{r.workspace_rel || "(radice sorgente)"}</span>
                <span className="text-zinc-500">Profilo «{r.profile_name}»</span>
                {(["flac", "mp3"] as const).map((d) => {
                  const c = r.counts[d];
                  return (
                    c && (
                      <span key={d} className="text-xs">
                        <strong className="uppercase">{d}</strong> {c.present} presenti
                        {c.removed > 0 && <span className="text-zinc-500"> · {c.removed} rimossi</span>}
                      </span>
                    )
                  );
                })}
                <button className="btn ml-auto !px-2 !py-0.5 !text-xs" onClick={() => setForget(r)}>
                  Dimentica questa esecuzione
                </button>
              </div>
              {open === r.id && <RunFiles run={r} />}
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        open={forget !== null}
        title={forget === "all" ? "Dimenticare tutto lo storico?" : "Dimenticare questa esecuzione?"}
        message={
          forget === "all"
            ? "Verranno cancellate tutte le voci dello storico e i segni «già esportato». I file esportati non vengono toccati."
            : "Verranno cancellate le voci di questa esecuzione. I file esportati non vengono toccati."
        }
        confirmLabel="Dimentica"
        danger
        onConfirm={() => (forget === "all" ? forgetAll.mutate() : forget && forgetRun.mutate(forget.id))}
        onCancel={() => setForget(null)}
      />
    </div>
  );
}

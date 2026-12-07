import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, ChevronDown, ChevronLeft, ChevronRight, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, type HistoryFileInfo, type HistoryRunInfo } from "../api/types";
import { fmtDateTime, plural } from "../lib";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { Spinner } from "./ui/Spinner";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const fmtSize = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(".", ",")} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);

function FileRow({ f }: { f: HistoryFileInfo }) {
  return (
    <li className="flex flex-wrap items-center gap-2 px-2 py-1">
      <span className="rounded bg-zinc-200 px-1 dark:bg-zinc-700">{f.label}</span>
      <span className="min-w-0 flex-1 break-all font-mono">
        {f.kind === "cover" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(copertina)</span>}
        {f.kind === "extra" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(extra)</span>}
        {f.kind === "manifest" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(manifest)</span>}
        {f.kind === "playlist" && <span className="mr-1 font-sans text-zinc-500 dark:text-zinc-400">(playlist)</span>}
        {f.dest_path}
      </span>
      <span className="text-zinc-500 dark:text-zinc-400">{fmtSize(f.size)}</span>
      {f.status === "written" && <Badge title="Verifica disattivata nel profilo">non verificato</Badge>}
      {f.removed_at ? (
        <Badge title={`${fmtDateTime(f.removed_at)}`}>
          rimosso{f.removed_reason ? `: ${f.removed_reason}` : ""}
        </Badge>
      ) : (
        <>
          <Badge tone="ok">
            <Check size={12} aria-hidden />
            scritto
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
  const [offset, setOffset] = useState(0);
  const q = useQuery({ queryKey: ["history-files", run.id, offset], queryFn: () => api.exportHistoryFiles(run.id, offset) });
  if (q.isLoading)
    return (
      <p className="flex items-center gap-2 px-3 py-2 text-xs text-zinc-500 dark:text-zinc-400">
        <Spinner size={14} /> Caricamento…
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
        {d.files.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">Nessun file.</li>}
      </ul>
      {d.total > 200 && (
        <div className="flex items-center gap-2 text-xs">
          <Button size="sm" iconOnly icon={ChevronLeft} label="Pagina precedente" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 200))} />
          {offset + 1}–{Math.min(offset + 200, d.total)} di {d.total}
          <Button size="sm" iconOnly icon={ChevronRight} label="Pagina successiva" disabled={offset + 200 >= d.total} onClick={() => setOffset(offset + 200)} />
        </div>
      )}
    </div>
  );
}

/** How long the history is kept (DESIGN 14.5): older entries are deleted at startup and once a day. */
function RetentionField() {
  const qc = useQueryClient();
  const g = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const [text, setText] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (days: number) => api.putGeneralSettings({ history_retention_days: days }),
    onSuccess: () => {
      setText(null);
      toast("Conservazione dello storico salvata");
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
      <label htmlFor="history-retention-days">Conserva lo storico per</label>
      <input
        id="history-retention-days"
        className="input w-20"
        type="number"
        min={0}
        value={value}
        onChange={(e) => setText(e.target.value)}
        aria-describedby="history-retention-help"
      />
      <span>giorni</span>
      <Button size="sm" disabled={!valid || text === null || save.isPending} onClick={() => save.mutate(n)}>
        Salva
      </Button>
      <span id="history-retention-help" className="text-xs text-zinc-500 dark:text-zinc-400">
        0 = senza limite (predefinito {g.data.default_history_retention_days}). Le voci più vecchie si eliminano all&apos;avvio e una volta al giorno.
      </span>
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
  };
  const forgetRun = useMutation({
    mutationFn: (id: number) => api.forgetHistoryRun(id),
    onSuccess: () => (toast("Esecuzione dimenticata"), done()),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const forgetAll = useMutation({
    mutationFn: () => api.forgetHistoryAll(),
    onSuccess: () => (toast("Storico svuotato"), done()),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const runs = q.data?.runs ?? [];
  return (
    <div className="space-y-4" data-testid="history-panel">
      <div className="card space-y-2 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-lg font-semibold">Storico export</h2>
          <Button variant="danger-ghost" icon={Trash2} className="ml-auto" disabled={runs.length === 0} onClick={() => setForget("all")}>
            Svuota storico
          </Button>
        </div>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          Elenco dei file scritti da FlacFlow, solo da consultare: nessuna funzione lo usa per decidere cosa fare (conflitti, pulizia,
          acquisti). Svuotare lo storico cancella solo queste voci: i file esportati non vengono mai toccati. Per controllare una cartella
          esportata usa la vista «Verifica cartella».
        </p>
        <RetentionField />
      </div>
      {q.isLoading && (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
          <Spinner /> Caricamento…
        </p>
      )}
      {q.data && runs.length === 0 && <EmptyState title="Nessun export registrato." />}
      {runs.length > 0 && (
        <ul className="card divide-y divide-zinc-100 dark:divide-zinc-800">
          {runs.map((r) => (
            <li key={r.id} data-testid="history-run">
              <div className="flex items-center gap-4 px-3 py-2 text-sm">
                <button className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap font-medium hover:underline" onClick={() => setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}>
                  {open === r.id ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} {fmtDateTime(r.finished_at)}
                </button>
                <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1">
                <span className="min-w-0 max-w-full truncate font-mono text-xs text-zinc-500 dark:text-zinc-400" title={r.workspace_rel || undefined}>{r.workspace_rel || "(radice sorgente)"}</span>
                {r.kind === "restructure" ? (
                  <>
                    <Badge tone="info">Applica struttura</Badge>
                    <span className="text-xs">{plural(r.restructured ?? 0, "file spostato", "file spostati")}</span>
                  </>
                ) : (
                  <span className="text-zinc-500 dark:text-zinc-400">Profilo «{r.profile_name}»</span>
                )}
                {DESTINATIONS.map((d) => {
                  const c = r.counts[d];
                  return (
                    c && (
                      <span key={d} className="text-xs">
                        <strong>{c.label ?? d.toUpperCase()}</strong> {plural(c.present, "presente", "presenti")}
                        {c.removed > 0 && <span className="text-zinc-500 dark:text-zinc-400"> · {plural(c.removed, "rimosso", "rimossi")}</span>}
                      </span>
                    )
                  );
                })}
                {r.automatic && (
                  <>
                    <Badge tone={r.auto_outcome?.startsWith("Richiede") ? "warn" : "info"}>Modalità automatica</Badge>
                    {r.auto_outcome && <span className="text-xs text-zinc-600 dark:text-zinc-400">{r.auto_outcome}</span>}
                  </>
                )}
                {(r.archived ?? 0) > 0 && <Badge tone="info">{plural(r.archived!, "originale archiviato", "originali archiviati")}</Badge>}
                </div>
                <Button size="sm" variant="danger-ghost" className="shrink-0" onClick={() => setForget(r)}>
                  Dimentica questa esecuzione
                </Button>
              </div>
              {open === r.id && <RunFiles run={r} />}
            </li>
          ))}
        </ul>
      )}
      {(q.data?.archive.length ?? 0) > 0 && (
        <div className="card space-y-2 p-4" data-testid="history-archive">
          <h2 className="text-lg font-semibold">Originali archiviati</h2>
          <p className="text-sm text-zinc-500 dark:text-zinc-400">
            Dove sono finiti gli originali spostati con «Archivia originali». È solo un'informazione; lo stesso elenco è nel report della pulizia.
          </p>
          <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
            {q.data!.archive.map((m) => (
              <li key={m.id} className="px-2 py-1">
                <span className="break-all font-mono">{m.from}</span>
                <ArrowRight size={12} aria-hidden className="mx-1 inline" />
                <span className="break-all font-mono">{m.to}</span>
                <span className="ml-2 text-zinc-500 dark:text-zinc-400">
                  {fmtDateTime(m.moved_at)} · {m.kind === "folder" ? "cartella" : "file"} · {plural(m.files, "file", "file")}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <ConfirmDialog
        open={forget !== null}
        title={forget === "all" ? "Svuotare lo storico?" : "Dimenticare questa esecuzione?"}
        message={
          forget === "all"
            ? "Verranno cancellate tutte le voci dello storico e le posizioni degli originali archiviati. I file esportati e archiviati non vengono toccati."
            : "Verranno cancellate le voci di questa esecuzione e degli originali archiviati con essa. I file esportati e archiviati non vengono toccati."
        }
        confirmLabel={forget === "all" ? "Svuota storico" : "Dimentica esecuzione"}
        danger
        onConfirm={() => (forget === "all" ? forgetAll.mutate() : forget && forgetRun.mutate(forget.id))}
        onCancel={() => setForget(null)}
      />
    </div>
  );
}

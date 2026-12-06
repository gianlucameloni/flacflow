import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, ChevronDown, ChevronLeft, ChevronRight, ShieldCheck, Square, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { AUDIT_LABEL, type AuditState, DESTINATIONS, type HistoryFileInfo, type HistoryRunInfo } from "../api/types";
import { fmtDateTime, plural } from "../lib";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { Progress } from "./ui/Progress";
import { Spinner } from "./ui/Spinner";
import { Segmented } from "./ui/Tabs";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const fmtSize = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(".", ",")} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);

const AUDIT_TONE: Record<AuditState, "ok" | "warn" | "error"> = { intact: "ok", modified: "error", missing: "error", outside: "warn" };

function AuditBadge({ f }: { f: HistoryFileInfo }) {
  if (!f.audit_state) return null;
  return (
    <Badge tone={AUDIT_TONE[f.audit_state]} title={`${f.audit_detail ?? "Controllato"} · ${fmtDateTime(f.audit_at)}`} data-testid="audit-badge">
      {AUDIT_LABEL[f.audit_state]}
    </Badge>
  );
}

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
            presente
          </Badge>
          <AuditBadge f={f} />
        </>
      )}
      <div className="w-full text-zinc-500 dark:text-zinc-400">
        {f.album_artist && `${f.album_artist} — `}
        {f.album_title}
        {f.src_rel && <span className="ml-2 font-mono">{f.src_rel}</span>}
        {f.audit_detail && f.audit_state !== "intact" && <span className="ml-2 text-red-700 dark:text-red-400">{f.audit_detail}</span>}
      </div>
    </li>
  );
}

const STATE_FILTER: { value: string; label: string }[] = [
  { value: "", label: "Tutti" },
  { value: "modified", label: "Modificati" },
  { value: "missing", label: "Mancanti" },
  { value: "outside", label: "Fuori radice" },
  { value: "intact", label: "Integri" },
  { value: "none", label: "Non verificati" },
];

function RunFiles({ run }: { run: HistoryRunInfo }) {
  const [offset, setOffset] = useState(0);
  const [state, setState] = useState("");
  const q = useQuery({ queryKey: ["history-files", run.id, offset, state], queryFn: () => api.exportHistoryFiles(run.id, offset, state) });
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
      <Segmented size="sm" label="Filtro per stato della verifica" value={state} onChange={(v) => (setState(v), setOffset(0))} items={STATE_FILTER} />
      <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {d.files.map((f) => (
          <FileRow key={f.id} f={f} />
        ))}
        {d.files.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">Nessun file con questo stato.</li>}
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

/** "Verifica export" (DESIGN 13.9): recheck the exported files against the history. */
function AuditCard({ onRefresh }: { onRefresh: () => void }) {
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["audit"], queryFn: api.auditState, refetchInterval: (q) => (q.state.data?.running ? 3000 : false) });
  const [mode, setMode] = useState<"quick" | "full">("quick");
  const [filter, setFilter] = useState("");
  const [text, setText] = useState("");
  const [offset, setOffset] = useState(0);
  const start = useMutation({
    mutationFn: () => api.auditStart({ mode }),
    onSuccess: (r) => (toast(`Verifica avviata su ${plural(r.total, "file", "file")}`, "info"), void qc.invalidateQueries({ queryKey: ["audit"] })),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const stop = useMutation({ mutationFn: api.auditCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["audit"] }) });
  const search = useQuery({
    queryKey: ["history-search", filter, text, offset],
    queryFn: () => api.exportHistorySearch({ state: filter, q: text, offset }),
    enabled: filter !== "" || text.trim() !== "",
  });
  void onRefresh;
  const a = st.data;
  const last = a?.last;
  const problems = last ? (last.counts.modified ?? 0) + (last.counts.missing ?? 0) + (last.counts.outside ?? 0) : 0;
  return (
    <div className="card space-y-2 p-4" data-testid="audit-card">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">Verifica export</h2>
        <Segmented
          size="sm"
          label="Modalità di verifica"
          value={mode}
          onChange={setMode}
          items={[
            { value: "quick", label: "Rapida" },
            { value: "full", label: "Completa" },
          ]}
        />
        {a?.running ? (
          <Button icon={Square} onClick={() => stop.mutate()} disabled={stop.isPending}>
            Interrompi
          </Button>
        ) : (
          <Button variant="primary" icon={ShieldCheck} onClick={() => start.mutate()} disabled={start.isPending} data-testid="audit-start">
            Verifica tutto lo storico
          </Button>
        )}
      </div>
      <p className="text-sm text-zinc-500 dark:text-zinc-400">
        Ricontrolla i file già esportati con dimensione e sha256 dello storico. Rapida: dimensione e data di modifica (l&apos;sha256 solo se la
        data è cambiata). Completa: sha256 di ogni file. I file non vengono mai modificati.
      </p>
      {a?.running && <Progress size="sm" done={a.done} total={a.total} label="Verifica export" detail={`${a.done}/${a.total}`} />}
      {last && !a?.running && (
        <p className="text-sm" data-testid="audit-last">
          Ultima verifica {last.mode === "full" ? "completa" : "rapida"}: {fmtDateTime(last.at)} · {plural(last.checked, "file controllato", "file controllati")}
          {last.cancelled && " (interrotta)"}:{" "}
          {(["intact", "modified", "missing", "outside"] as AuditState[])
            .filter((k) => (last.counts[k] ?? 0) > 0)
            .map((k) => `${last.counts[k]} ${AUDIT_LABEL[k]}`)
            .join(", ") || "nessuno"}
          .{problems > 0 && <Badge tone="error" className="ml-2">{plural(problems, "problema", "problemi")}</Badge>}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Segmented size="sm" label="Filtro per stato" value={filter} onChange={(v) => (setFilter(v), setOffset(0))} items={STATE_FILTER} />
        <input className="input w-56" placeholder="Cerca nel percorso…" aria-label="Cerca nei file esportati" value={text} onChange={(e) => (setText(e.target.value), setOffset(0))} />
      </div>
      {search.data && (
        <div className="space-y-1" data-testid="audit-results">
          <ul className="max-h-80 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
            {search.data.files.map((f) => (
              <FileRow key={f.id} f={f} />
            ))}
            {search.data.files.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">Nessun file.</li>}
          </ul>
          {search.data.total > 200 && (
            <div className="flex items-center gap-2 text-xs">
              <Button size="sm" iconOnly icon={ChevronLeft} label="Pagina precedente" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 200))} />
              {offset + 1}–{Math.min(offset + 200, search.data.total)} di {search.data.total}
              <Button size="sm" iconOnly icon={ChevronRight} label="Pagina successiva" disabled={offset + 200 >= search.data.total} onClick={() => setOffset(offset + 200)} />
            </div>
          )}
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
    onSuccess: () => (toast("Storico dimenticato"), done()),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const verifyRun = useMutation({
    mutationFn: (id: number) => api.auditStart({ mode: "quick", run_id: id }),
    onSuccess: (r) => (toast(`Verifica rapida avviata su ${plural(r.total, "file", "file")}`, "info"), void qc.invalidateQueries({ queryKey: ["audit"] })),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const runs = q.data?.runs ?? [];
  return (
    <div className="space-y-4" data-testid="history-panel">
      <div className="card space-y-2 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-lg font-semibold">Storico export</h2>
          <Button variant="danger-ghost" icon={Trash2} className="ml-auto" disabled={runs.length === 0} onClick={() => setForget("all")}>
            Dimentica tutto
          </Button>
        </div>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          FlacFlow ricorda i file che ha scritto (e verificato) anche dopo la chiusura del workspace: serve per il segno «già esportato» e per
          riconoscere gli export precedenti quando un album cambia percorso. Dimenticare lo storico cancella solo queste voci: i file
          esportati non vengono mai toccati.
        </p>
      </div>
      <AuditCard onRefresh={() => void qc.invalidateQueries({ queryKey: ["export-history"] })} />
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
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2 text-sm">
                <button className="inline-flex items-center gap-1 font-medium hover:underline" onClick={() => setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}>
                  {open === r.id ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} {fmtDateTime(r.finished_at)}
                </button>
                <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">{r.workspace_rel || "(radice sorgente)"}</span>
                <span className="text-zinc-500 dark:text-zinc-400">Profilo «{r.profile_name}»</span>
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
                {(["modified", "missing", "outside"] as AuditState[])
                  .filter((k) => (r.audit?.[k] ?? 0) > 0)
                  .map((k) => (
                    <Badge key={k} tone={AUDIT_TONE[k]} data-testid="run-audit">
                      {r.audit![k]} {AUDIT_LABEL[k]}
                    </Badge>
                  ))}
                {(r.archived ?? 0) > 0 && <Badge tone="info">{plural(r.archived!, "originale archiviato", "originali archiviati")}</Badge>}
                <Button size="sm" className="ml-auto" icon={ShieldCheck} onClick={() => verifyRun.mutate(r.id)} disabled={verifyRun.isPending}>
                  Verifica
                </Button>
                <Button size="sm" variant="danger-ghost" onClick={() => setForget(r)}>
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
            Dove sono finiti gli originali spostati con «Archivia originali». Servono a riconoscere con certezza un album archiviato se lo
            riapri dall&apos;archivio.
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
        title={forget === "all" ? "Dimenticare tutto lo storico?" : "Dimenticare questa esecuzione?"}
        message={
          forget === "all"
            ? "Verranno cancellate tutte le voci dello storico, i segni «già esportato» e le posizioni degli originali archiviati. I file esportati e archiviati non vengono toccati."
            : "Verranno cancellate le voci di questa esecuzione e degli originali archiviati con essa. I file esportati e archiviati non vengono toccati."
        }
        confirmLabel={forget === "all" ? "Dimentica tutto" : "Dimentica esecuzione"}
        danger
        onConfirm={() => (forget === "all" ? forgetAll.mutate() : forget && forgetRun.mutate(forget.id))}
        onCancel={() => setForget(null)}
      />
    </div>
  );
}

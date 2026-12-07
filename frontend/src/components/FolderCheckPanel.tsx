import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FolderOpen, ShieldCheck, Square } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { FolderCheckFile, FolderCheckReport } from "../api/types";
import { fmtDateTime, plural } from "../lib";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Progress } from "./ui/Progress";
import { Segmented } from "./ui/Tabs";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const TONE = { ok: "ok", warning: "warn", error: "error" } as const;
const LABEL = { ok: "ok", warning: "avviso", error: "errore" } as const;

function FileRow({ f }: { f: FolderCheckFile }) {
  return (
    <li className="flex flex-wrap items-start gap-2 px-2 py-1" data-testid="check-file" data-status={f.status}>
      <Badge tone={TONE[f.status]}>{LABEL[f.status]}</Badge>
      <span className="rounded bg-zinc-200 px-1 uppercase dark:bg-zinc-700">{f.format}</span>
      <span className="min-w-0 flex-1 break-all font-mono">{f.path}</span>
      {f.issues.length > 0 && (
        <ul className="w-full list-disc pl-6 text-zinc-600 dark:text-zinc-400">
          {f.issues.map((i, n) => (
            <li key={n} className={i.level === "error" ? "text-red-700 dark:text-red-400" : "text-amber-700 dark:text-amber-400"}>
              {i.message}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Report({ rep }: { rep: FolderCheckReport }) {
  const [filter, setFilter] = useState<"problems" | "all">("problems");
  const t = rep.totals;
  const files = filter === "problems" ? rep.files.filter((f) => f.status !== "ok") : rep.files;
  const problems = t.errors + t.manifest_problems;
  return (
    <div className="space-y-3" data-testid="check-report">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <strong>{rep.folder}</strong>
        <span className="text-zinc-500 dark:text-zinc-400">{fmtDateTime(rep.finished_at)}</span>
        {rep.cancelled && <Badge tone="warn">interrotta</Badge>}
        <Badge tone={problems > 0 ? "error" : t.warnings > 0 ? "warn" : "ok"}>
          {problems > 0 ? plural(problems, "problema", "problemi") : t.warnings > 0 ? plural(t.warnings, "avviso", "avvisi") : "nessun problema"}
        </Badge>
        <a className="btn ml-auto" href="api/folder-check/report?download=true" download data-testid="check-download">
          <Download size={14} aria-hidden /> Scarica il report (JSON)
        </a>
      </div>
      {rep.error && <Alert tone="error">{rep.error}</Alert>}
      <p className="text-sm" data-testid="check-totals">
        {plural(t.files, "file controllato", "file controllati")}: {t.ok} ok, {plural(t.warnings, "avviso", "avvisi")}, {plural(t.errors, "errore", "errori")}
        {rep.manifests.length > 0 && `; manifest: ${plural(t.manifest_problems, "differenza", "differenze")}`}.
      </p>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        Tag obbligatori ({rep.required_tags_source === "common" ? "regola «Controlla tag obbligatori» della Pipeline Comune" : "elenco predefinito della regola"}):{" "}
        <span className="font-mono">{rep.required_tags.join(", ")}</span>
      </p>
      {rep.manifests.map((m) => {
        const x = m.manifest;
        const bad = x.mismatched.length + x.missing.length + (x.error ? 1 : 0);
        return (
          <div key={m.folder} className="rounded border border-zinc-200 p-2 text-xs dark:border-zinc-800" data-testid="check-manifest">
            <div className="flex flex-wrap items-center gap-2">
              <strong>flacflow.json</strong> <span className="font-mono">{m.folder}</span>
              <Badge tone={bad ? "error" : "ok"}>{bad ? plural(bad, "differenza", "differenze") : `${x.ok}/${x.checked} file coincidono`}</Badge>
            </div>
            {x.error && <div className="text-red-700 dark:text-red-400">{x.error}</div>}
            {x.mismatched.length > 0 && (
              <ul className="list-disc pl-5">
                {x.mismatched.map((e) => (
                  <li key={e.path} className="break-all">
                    <span className="font-mono">{e.path}</span>: {e.reason}
                  </li>
                ))}
              </ul>
            )}
            {x.missing.length > 0 && (
              <ul className="list-disc pl-5">
                {x.missing.map((e) => (
                  <li key={e} className="break-all">
                    <span className="font-mono">{e}</span>: file mancante
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
      <Segmented
        size="sm"
        label="Quali file mostrare"
        value={filter}
        onChange={setFilter}
        items={[
          { value: "problems", label: "Solo con problemi" },
          { value: "all", label: "Tutti" },
        ]}
      />
      <ul className="max-h-[28rem] divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {files.map((f) => (
          <FileRow key={f.path} f={f} />
        ))}
        {files.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">Nessun file da mostrare.</li>}
      </ul>
      {rep.truncated > 0 && <p className="text-xs text-zinc-500 dark:text-zinc-400">…e altri {rep.truncated} file nel report scaricabile.</p>}
    </div>
  );
}

/** "Verifica cartella" (DESIGN 14.4): decode, tags, cover and manifest of a folder under the export roots. */
export function FolderCheckPanel() {
  const qc = useQueryClient();
  const [picker, setPicker] = useState(false);
  const [path, setPath] = useState("");
  const st = useQuery({ queryKey: ["folder-check"], queryFn: api.folderCheckState, refetchInterval: (q) => (q.state.data?.running ? 3000 : false) });
  const hasReport = !!st.data?.has_report && !st.data?.running;
  const report = useQuery({ queryKey: ["folder-check-report"], queryFn: api.folderCheckReport, enabled: hasReport });
  const start = useMutation({
    mutationFn: () => api.folderCheckStart(path),
    onSuccess: (r) => (toast(`Verifica avviata su ${plural(r.total, "file", "file")}`, "info"), void qc.invalidateQueries({ queryKey: ["folder-check"] })),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const stop = useMutation({ mutationFn: api.folderCheckCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["folder-check"] }) });
  const running = !!st.data?.running;
  return (
    <div className="space-y-4" data-testid="folder-check-panel">
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">Verifica cartella</h2>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          Scegli una cartella dentro le radici di export o di riferimento. FlacFlow decodifica ogni file audio (<code>flac -t</code> per i FLAC, ffmpeg per MP3, Opus e M4A),
          controlla i tag obbligatori e la copertina e, se nella cartella di un album c&apos;è un <code>flacflow.json</code>, confronta dimensione e sha256 dei
          file con il manifest. I file non vengono mai modificati; il report non viene salvato oltre la sessione, ma si può scaricare.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button icon={FolderOpen} onClick={() => setPicker(true)} disabled={running}>
            Scegli cartella…
          </Button>
          <span className="min-w-0 break-all font-mono text-xs" data-testid="check-path">
            {path || "Nessuna cartella scelta"}
          </span>
          {running ? (
            <Button icon={Square} onClick={() => stop.mutate()} disabled={stop.isPending}>
              Interrompi
            </Button>
          ) : (
            <Button variant="primary" icon={ShieldCheck} disabled={!path || start.isPending} onClick={() => start.mutate()} data-testid="check-start">
              Avvia verifica
            </Button>
          )}
        </div>
        {running && st.data && <Progress size="sm" done={st.data.done} total={st.data.total} label="Verifica cartella" detail={`${st.data.done}/${st.data.total}`} />}
      </div>
      {report.data && !running && (
        <div className="card p-4">
          <Report rep={report.data} />
        </div>
      )}
      <ExportFolderPicker
        open={picker}
        initial={path}
        title="Cartella da verificare"
        kind="check"
        onPick={(p) => {
          setPath(p);
          setPicker(false);
        }}
        onCancel={() => setPicker(false)}
      />
    </div>
  );
}

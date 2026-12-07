import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, ChevronDown, ChevronRight, Download, FolderOpen, Search, Square, Wand2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, type RestructureAlbum, type RestructurePreview, type RestructureReport, destLabel } from "../api/types";
import { fmtDateTime, plural } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { TemplatePreviewList } from "./TemplatePreviewList";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Progress } from "./ui/Progress";
import { Section } from "./ui/Section";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const DEFAULT_TEMPLATE = "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}";
const KIND_LABEL = { image: "immagine", extra: "extra", manifest: "manifest", playlist: "playlist" } as const;

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function AlbumRow({ album, off, setOff }: { album: RestructureAlbum; off: Set<string>; setOff: (ids: string[], on: boolean) => void }) {
  const [open, setOpen] = useState(false);
  const ids = album.files.map((f) => f.id);
  const selected = ids.filter((i) => !off.has(i)).length;
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (box.current) box.current.indeterminate = selected > 0 && selected < ids.length;
  }, [selected, ids.length]);
  return (
    <li data-testid="restructure-album">
      <div className="flex flex-wrap items-center gap-2 px-3 py-1.5 text-sm">
        <input ref={box} type="checkbox" checked={selected === ids.length} onChange={(e) => setOff(ids, e.target.checked)} aria-label={`Seleziona l'album ${album.label}`} />
        <button className="inline-flex min-w-0 items-center gap-1 text-left font-medium hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
          <span className="truncate">{album.label}</span>
        </button>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">
          {selected}/{plural(ids.length, "file", "file")}
          {album.related.length > 0 && ` · ${plural(album.related.length, "file collegato", "file collegati")}`}
        </span>
      </div>
      {open && (
        <ul className="space-y-1 px-3 pb-2 pl-10 text-xs">
          {album.files.map((f) => (
            <li key={f.id} className="flex items-start gap-2" data-testid="restructure-file">
              <input type="checkbox" className="mt-0.5" checked={!off.has(f.id)} onChange={(e) => setOff([f.id], e.target.checked)} aria-label={`Seleziona ${f.from}`} />
              <span className="min-w-0 break-all font-mono">
                {f.from} <ArrowRight size={12} aria-hidden className="inline" /> <span className="text-indigo-700 dark:text-indigo-300">{f.to}</span>
              </span>
            </li>
          ))}
          {album.related.map((r) => (
            <li key={r.from} className="flex items-start gap-2 text-zinc-600 dark:text-zinc-400">
              <Badge tone={r.skip ? "warn" : "neutral"}>{KIND_LABEL[r.kind]}</Badge>
              <span className="min-w-0 break-all font-mono">
                {r.from} <ArrowRight size={12} aria-hidden className="inline" /> {r.to}
                {r.skip && <span className="ml-2 font-sans text-amber-700 dark:text-amber-400">non si sposta: {r.skip}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Excluded({ title, count, tone, children }: { title: string; count: number; tone: "neutral" | "warn" | "error"; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  if (count === 0) return null;
  return (
    <div className="rounded border border-zinc-200 dark:border-zinc-800">
      <button className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
        {title} <Badge tone={tone}>{count}</Badge>
      </button>
      {open && <ul className="max-h-72 space-y-1 overflow-auto px-3 pb-2 text-xs">{children}</ul>}
    </div>
  );
}

function Preview({ pv, off, setOff }: { pv: RestructurePreview; off: Set<string>; setOff: (ids: string[], on: boolean) => void }) {
  const t = pv.totals;
  // the chips follow the selection: only the checked files, the albums they belong to and those albums' related files
  const picked = pv.albums.filter((a) => a.files.some((f) => !off.has(f.id)));
  const nFiles = pv.albums.reduce((n, a) => n + a.files.filter((f) => !off.has(f.id)).length, 0);
  const nRelated = picked.reduce((n, a) => n + a.related.length, 0);
  return (
    <div className="space-y-3" data-testid="restructure-preview">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={nFiles ? "info" : "neutral"} data-testid="restructure-chip-files">{plural(nFiles, "file da spostare", "file da spostare")}</Badge>
        <Badge>{plural(picked.length, "album", "album")}</Badge>
        <Badge>{plural(nRelated, "file collegato", "file collegati")}</Badge>
        <Badge>{t.in_place} già al loro posto</Badge>
        {t.missing > 0 && <Badge tone="warn">{plural(t.missing, "file con variabili mancanti", "file con variabili mancanti")}</Badge>}
        {t.conflicts > 0 && <Badge tone="error">{plural(t.conflicts, "conflitto", "conflitti")}</Badge>}
        {t.unreadable > 0 && <Badge tone="error">{plural(t.unreadable, "file illeggibile", "file illeggibili")}</Badge>}
        {t.symlinks_skipped > 0 && <Badge>{plural(t.symlinks_skipped, "collegamento simbolico saltato", "collegamenti simbolici saltati")}</Badge>}
      </div>
      {pv.warnings.map((w) => (
        <Alert key={w} tone="warn">
          {w}
        </Alert>
      ))}
      {t.movable === 0 ? (
        <p className="text-sm text-zinc-500 dark:text-zinc-400">Niente da spostare con questo template.</p>
      ) : (
        <ul className="max-h-[32rem] divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
          {pv.albums.map((a) => (
            <AlbumRow key={a.key} album={a} off={off} setOff={setOff} />
          ))}
        </ul>
      )}
      <Excluded title="Già al loro posto" count={t.in_place} tone="neutral">
        {pv.in_place.map((p) => (
          <li key={p} className="break-all font-mono">
            {p}
          </li>
        ))}
      </Excluded>
      <Excluded title="Variabili del template mancanti" count={t.missing} tone="warn">
        {pv.missing.map((m) => (
          <li key={m.path}>
            <span className="break-all font-mono">{m.path}</span>
            <span className="block text-amber-700 dark:text-amber-400">{m.reasons.join("; ")}</span>
          </li>
        ))}
      </Excluded>
      <Excluded title="Conflitti" count={t.conflicts} tone="error">
        {pv.conflicts.map((c) => (
          <li key={c.path}>
            <span className="break-all font-mono">
              {c.path} <ArrowRight size={12} aria-hidden className="inline" /> {c.to}
            </span>
            <span className="block text-red-700 dark:text-red-400">{c.reason}</span>
          </li>
        ))}
      </Excluded>
      <Excluded title="File illeggibili" count={t.unreadable} tone="error">
        {pv.unreadable.map((u) => (
          <li key={u.path} className="break-all font-mono">
            {u.path} <span className="font-sans text-red-700 dark:text-red-400">{u.error}</span>
          </li>
        ))}
      </Excluded>
    </div>
  );
}

function Report({ rep }: { rep: RestructureReport }) {
  const t = rep.totals;
  const bad = (t.failed ?? 0) + (t.related_failed ?? 0);
  const [all, setAll] = useState(false);
  const rows = all ? rep.files : rep.files.filter((f) => f.status !== "moved");
  return (
    <div className="space-y-3" data-testid="restructure-report">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <strong className="break-all">{rep.folder}</strong>
        <span className="text-zinc-500 dark:text-zinc-400">{fmtDateTime(rep.finished_at)}</span>
        {rep.cancelled && <Badge tone="warn">interrotto</Badge>}
        <Badge tone={bad > 0 ? "error" : "ok"}>{bad > 0 ? plural(bad, "errore", "errori") : "nessun errore"}</Badge>
        <a className="btn ml-auto" href="api/restructure/report?download=true" download data-testid="restructure-download">
          <Download size={14} aria-hidden /> Scarica il report (JSON)
        </a>
      </div>
      {rep.error && <Alert tone="error">{rep.error}</Alert>}
      <p className="text-sm" data-testid="restructure-totals">
        {plural(t.moved, "file spostato", "file spostati")} ({t.renamed ?? 0} rinominati, {t.copied ?? 0} copiati e verificati), {plural(t.related_moved, "file collegato", "file collegati")}
        {(t.playlists_rewritten ?? 0) > 0 && `, ${plural(t.playlists_rewritten, "playlist riscritta", "playlist riscritte")}`}, {plural(t.removed_folders, "cartella vuota rimossa", "cartelle vuote rimosse")}.
        {(t.failed ?? 0) > 0 && ` Non riusciti: ${t.failed}.`}
        {(t.not_done ?? 0) > 0 && ` Non eseguiti: ${t.not_done}.`}
        {(t.related_skipped ?? 0) > 0 && ` File collegati lasciati dove sono: ${t.related_skipped}.`}
      </p>
      <label className="flex items-center gap-2 text-xs">
        <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Mostra anche i file spostati
      </label>
      <ul className="max-h-96 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {rows.map((f, i) => (
          <li key={i} className="flex flex-wrap items-start gap-2 px-2 py-1">
            <Badge tone={f.status === "moved" ? "ok" : f.status === "failed" ? "error" : "warn"}>{f.status === "moved" ? "spostato" : f.status === "failed" ? "errore" : f.status === "skipped" ? "saltato" : "non eseguito"}</Badge>
            <span className="min-w-0 flex-1 break-all font-mono">
              {f.from} <ArrowRight size={12} aria-hidden className="inline" /> {f.to}
              {f.error && <span className="ml-2 font-sans text-red-700 dark:text-red-400">{f.error}</span>}
            </span>
          </li>
        ))}
        {rows.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">Nessuna voce da mostrare.</li>}
      </ul>
    </div>
  );
}

/** "Applica struttura" (DESIGN 14.7): reorganise a folder under the export roots with a template. */
export function RestructurePanel() {
  const qc = useQueryClient();
  const [picker, setPicker] = useState(false);
  const [path, setPath] = useState("");
  const [source, setSource] = useState("custom");
  const [template, setTemplate] = useState(DEFAULT_TEMPLATE);
  const [pv, setPv] = useState<RestructurePreview | null>(null);
  const [off, setOffState] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState(false);

  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const choices = useMemo(
    () =>
      (profiles.data ?? []).flatMap((p) =>
        DESTINATIONS.map((d) => ({ value: `${p.id}:${d}`, label: `${p.name} · ${destLabel(d, undefined, d === "opus" ? p.opus : undefined)}`, template: p[d].template })),
      ),
    [profiles.data],
  );
  const debounced = useDebounced(template);
  const check = useQuery({ queryKey: ["restructure-template-check", debounced], queryFn: () => api.restructureTemplateCheck(debounced), retry: false });
  const tplError = check.data && !check.data.ok ? check.data.error : null;
  const tplEmpty = !template.trim();

  const st = useQuery({ queryKey: ["restructure"], queryFn: api.restructureState, refetchInterval: (q) => (q.state.data?.running ? 3000 : false) });
  const running = !!st.data?.running;
  const hasReport = !!st.data?.has_report && !running;
  const report = useQuery({ queryKey: ["restructure-report"], queryFn: api.restructureReport, enabled: hasReport });

  const clear = () => {
    setPv(null);
    setOffState(new Set());
  };
  const setOff = (ids: string[], on: boolean) =>
    setOffState((prev) => {
      const next = new Set(prev);
      for (const i of ids) (on ? next.delete(i) : next.add(i));
      return next;
    });
  // the preview is a background job: start it, then fetch the plan when the job has finished
  const [waiting, setWaiting] = useState(false);
  const analyze = useMutation({
    mutationFn: () => api.restructurePreview(path, template),
    onSuccess: () => {
      clear();
      setWaiting(true);
      void qc.invalidateQueries({ queryKey: ["restructure"] });
    },
    onError: (e) => (clear(), toast(errMsg(e), "error")),
  });
  useEffect(() => {
    const d = st.data;
    if (!waiting || !d || d.running) return;
    setWaiting(false);
    if (d.preview_error) toast(d.preview_error, "error");
    else if (d.preview_cancelled) toast("Analisi interrotta", "info");
    else if (d.has_preview)
      api
        .restructurePlan()
        .then((r) => {
          setPv(r);
          setOffState(new Set());
        })
        .catch((e) => toast(errMsg(e), "error"));
  }, [waiting, st.data]);
  const files = pv ? pv.albums.flatMap((a) => a.files.map((f) => f.id)).filter((i) => !off.has(i)) : [];
  const start = useMutation({
    mutationFn: () => api.restructureStart({ path, template, token: pv!.token, files }),
    onSuccess: (r) => {
      setConfirm(false);
      clear();
      toast(`Applica struttura avviato su ${plural(r.total, "file", "file")}`, "info");
      void qc.invalidateQueries({ queryKey: ["restructure"] });
    },
    onError: (e) => {
      setConfirm(false);
      toast(errMsg(e), "error");
      if (/anteprima/i.test(errMsg(e))) analyze.mutate(); // the tree changed: new scan job
    },
  });
  const stop = useMutation({ mutationFn: api.restructureCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["restructure"] }) });
  const canAnalyze = !!path && !tplEmpty && !tplError && !running && !analyze.isPending && !waiting;

  return (
    <div className="space-y-4" data-testid="restructure-panel">
      <Section
        step={1}
        title="Cartella e template"
        subtitle="Scegli una cartella dentro le radici di export e il template che decide dove va ogni file."
      >
        <div className="flex flex-wrap items-center gap-2">
          <Button icon={FolderOpen} onClick={() => setPicker(true)} disabled={running}>
            Scegli cartella…
          </Button>
          <span className="min-w-0 break-all font-mono text-xs" data-testid="restructure-path">
            {path || "Nessuna cartella scelta"}
          </span>
        </div>
        <Field label="Template">
          <select
            className="select w-auto max-w-full"
            aria-label="Template di un profilo"
            value={source}
            onChange={(e) => {
              setSource(e.target.value);
              const c = choices.find((x) => x.value === e.target.value);
              if (c) setTemplate(c.template);
              clear();
            }}
          >
            <option value="custom">Template scritto qui</option>
            {choices.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Template del percorso" hint="Il percorso è relativo alla cartella scelta. L'estensione di ogni file resta quella che ha.">
          <textarea
            className={`input font-mono ${tplError ? "!border-red-500" : ""}`}
            rows={2}
            spellCheck={false}
            value={template}
            aria-label="Template del percorso"
            onChange={(e) => {
              setTemplate(e.target.value);
              setSource("custom");
              clear();
            }}
          />
        </Field>
        {tplError && (
          <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900 dark:border-red-800 dark:bg-red-950/40 dark:text-red-200">
            <div>
              {tplError.message} (posizione {tplError.position})
            </div>
            <pre className="font-mono text-xs">
              {debounced}
              {"\n"}
              {" ".repeat(tplError.position)}^
            </pre>
          </div>
        )}
        {!tplError && !tplEmpty && <TemplatePreviewList template={debounced} ext="flac" prefix={path || undefined} />}
        <div>
          <Button variant="primary" icon={Search} disabled={!canAnalyze} onClick={() => analyze.mutate()} data-testid="restructure-analyze">
            {analyze.isPending || waiting ? "Analisi in corso…" : "Analizza cartella"}
          </Button>
        </div>
      </Section>

      {pv && !running && (
        <Section
          step={2}
          title="Anteprima"
          subtitle="Vecchio percorso, nuovo percorso. Togli la spunta ai file o agli album da lasciare dove sono."
          actions={
            <Button variant="primary" icon={Wand2} disabled={files.length === 0 || start.isPending} onClick={() => setConfirm(true)} data-testid="restructure-apply">
              Applica a {plural(files.length, "file", "file")}
            </Button>
          }
        >
          <Preview pv={pv} off={off} setOff={setOff} />
        </Section>
      )}

      {running && st.data && (
        <Section title={st.data.phase === "scan" ? "Analisi della cartella in corso" : "Applica struttura in corso"}>
          <Progress
            size="sm"
            done={st.data.done}
            total={st.data.total}
            label={st.data.phase === "scan" ? "Analisi cartella" : "Applica struttura"}
            detail={st.data.phase === "scan" ? `${st.data.done}${st.data.total ? `/${st.data.total}` : ""} file letti` : `${st.data.done}/${st.data.total}`}
          />
          <div>
            <Button icon={Square} onClick={() => stop.mutate()} disabled={stop.isPending}>
              Interrompi
            </Button>
          </div>
        </Section>
      )}

      {report.data && !running && (
        <Section title="Report">
          <Report rep={report.data} />
        </Section>
      )}

      <ConfirmDialog
        open={confirm}
        title="Spostare i file?"
        message={
          <>
            Verranno spostati {plural(files.length, "file audio", "file audio")} dentro <span className="break-all font-mono">{path}</span>, con i file collegati degli album completi. Nessun file viene
            sovrascritto. Le cartelle che restano vuote si eliminano.
          </>
        }
        confirmLabel={`Sposta ${plural(files.length, "file", "file")}`}
        busy={start.isPending}
        onConfirm={() => start.mutate()}
        onCancel={() => setConfirm(false)}
      />
      <ExportFolderPicker
        open={picker}
        initial={path}
        title="Cartella da riorganizzare"
        kind="export"
        onPick={(p) => {
          setPath(p);
          setPicker(false);
          clear();
        }}
        onCancel={() => setPicker(false)}
      />
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, ChevronDown, ChevronRight, Download, FolderOpen, Search, Square, Wand2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, type RestructureAlbum, type RestructurePreview, type RestructureReport, destLabel } from "../api/types";
import { fmtDateTime } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { TemplateFunctionsHelp } from "./TemplateFunctionsHelp";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Progress } from "./ui/Progress";
import { Section } from "./ui/Section";
import { labelMap, tMsg, useT } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
// i18n-ignore (template syntax)
const DEFAULT_TEMPLATE = "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}";
const KIND_LABEL = labelMap<"image" | "extra" | "manifest" | "playlist" | "checksum">("restructureKind");

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function AlbumRow({ album, off, setOff }: { album: RestructureAlbum; off: Set<string>; setOff: (ids: string[], on: boolean) => void }) {
  const t = useT();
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
        <input ref={box} type="checkbox" checked={selected === ids.length} onChange={(e) => setOff(ids, e.target.checked)} aria-label={t("tools.selectAlbumNamed", { name: t.msg(album.label) })} />
        <button className="inline-flex min-w-0 items-center gap-1 text-left font-medium hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
          <span className="truncate">{t.msg(album.label)}</span>
        </button>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">
          {t("tools.selectedOfFiles", { selected, n: ids.length })}
          {album.related.length > 0 && ` · ${t("tools.relatedFilesN", { n: album.related.length })}`}
        </span>
      </div>
      {open && (
        <ul className="space-y-1 px-3 pb-2 pl-10 text-xs">
          {album.files.map((f) => (
            <li key={f.id} className="flex items-start gap-2" data-testid="restructure-file">
              <input type="checkbox" className="mt-0.5" checked={!off.has(f.id)} onChange={(e) => setOff([f.id], e.target.checked)} aria-label={t("tools.selectNamed", { name: f.from })} />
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
                {r.skip && <span className="ml-2 font-sans text-amber-700 dark:text-amber-400">{t("tools.notMoved", { reason: t.msg(r.skip) })}</span>}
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
  const t = useT();
  const tot = pv.totals;
  // the chips follow the selection: only the checked files, the albums they belong to and those albums' related files
  const picked = pv.albums.filter((a) => a.files.some((f) => !off.has(f.id)));
  const nFiles = pv.albums.reduce((n, a) => n + a.files.filter((f) => !off.has(f.id)).length, 0);
  const nRelated = picked.reduce((n, a) => n + a.related.length, 0);
  return (
    <div className="space-y-3" data-testid="restructure-preview">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={nFiles ? "info" : "neutral"} data-testid="restructure-chip-files">{t("tools.filesToMoveN", { n: nFiles })}</Badge>
        <Badge>{t("count.album", { n: picked.length })}</Badge>
        <Badge>{t("tools.relatedFilesN", { n: nRelated })}</Badge>
        <Badge>{t("tools.inPlaceN", { n: tot.in_place })}</Badge>
        {tot.missing > 0 && <Badge tone="warn">{t("tools.missingVarsN", { n: tot.missing })}</Badge>}
        {tot.conflicts > 0 && <Badge tone="error">{t("tools.conflictsN", { n: tot.conflicts })}</Badge>}
        {tot.unreadable > 0 && <Badge tone="error">{t("tools.unreadableN", { n: tot.unreadable })}</Badge>}
        {tot.symlinks_skipped > 0 && <Badge>{t("tools.symlinksSkippedN", { n: tot.symlinks_skipped })}</Badge>}
      </div>
      {pv.warnings.map((w, i) => (
        <Alert key={i} tone="warn">
          {t.msg(w)}
        </Alert>
      ))}
      {tot.movable === 0 ? (
        <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("tools.nothingToMove")}</p>
      ) : (
        <ul className="max-h-[32rem] divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
          {pv.albums.map((a) => (
            <AlbumRow key={a.key} album={a} off={off} setOff={setOff} />
          ))}
        </ul>
      )}
      <Excluded title={t("tools.alreadyInPlace")} count={tot.in_place} tone="neutral">
        {pv.in_place.map((p) => (
          <li key={p} className="break-all font-mono">
            {p}
          </li>
        ))}
      </Excluded>
      <Excluded title={t("tools.missingTemplateVariables")} count={tot.missing} tone="warn">
        {pv.missing.map((m) => (
          <li key={m.path}>
            <span className="break-all font-mono">{m.path}</span>
            <span className="block text-amber-700 dark:text-amber-400">{m.reasons.join("; ")}</span>
          </li>
        ))}
      </Excluded>
      <Excluded title={t("tools.conflicts")} count={tot.conflicts} tone="error">
        {pv.conflicts.map((c) => (
          <li key={c.path}>
            <span className="break-all font-mono">
              {c.path} <ArrowRight size={12} aria-hidden className="inline" /> {c.to}
            </span>
            <span className="block text-red-700 dark:text-red-400">{t.msg(c.reason)}</span>
          </li>
        ))}
      </Excluded>
      <Excluded title={t("tools.unreadableFiles2")} count={tot.unreadable} tone="error">
        {pv.unreadable.map((u) => (
          <li key={u.path} className="break-all font-mono">
            {u.path} <span className="font-sans text-red-700 dark:text-red-400">{t.msg(u.error)}</span>
          </li>
        ))}
      </Excluded>
    </div>
  );
}

function Report({ rep }: { rep: RestructureReport }) {
  const t = useT();
  const tot = rep.totals;
  const bad = (tot.failed ?? 0) + (tot.related_failed ?? 0);
  const [all, setAll] = useState(false);
  const rows = all ? rep.files : rep.files.filter((f) => f.status !== "moved");
  return (
    <div className="space-y-3" data-testid="restructure-report">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <strong className="break-all">{rep.folder}</strong>
        <span className="text-zinc-500 dark:text-zinc-400">{fmtDateTime(rep.finished_at)}</span>
        {rep.cancelled && <Badge tone="warn">{t("tools.stopped2")}</Badge>}
        <Badge tone={bad > 0 ? "error" : "ok"}>{bad > 0 ? t("count.error", { n: bad }) : t("tools.noErrors")}</Badge>
        <a className="btn ml-auto" href="api/restructure/report?download=true" download data-testid="restructure-download">
          <Download size={14} aria-hidden /> {t("tools.downloadTheReport")}
        </a>
      </div>
      {rep.error && <Alert tone="error">{t.msg(rep.error)}</Alert>}
      <p className="text-sm" data-testid="restructure-totals">
        {t("tools.reportTotals", {
          moved: t("tools.filesMovedN", { n: tot.moved ?? 0 }),
          renamed: tot.renamed ?? 0,
          copied: tot.copied ?? 0,
          related: t("tools.relatedFilesMovedN", { n: tot.related_moved ?? 0 }),
          playlists: (tot.playlists_rewritten ?? 0) > 0 ? `, ${t("tools.playlistsRewrittenN", { n: tot.playlists_rewritten ?? 0 })}` : "",
          folders: t("tools.emptyFoldersRemovedN", { n: tot.removed_folders ?? 0 }),
        })}
        {(tot.failed ?? 0) > 0 && ` ${t("tools.failedN", { n: tot.failed ?? 0 })}`}
        {(tot.not_done ?? 0) > 0 && ` ${t("tools.notDoneN", { n: tot.not_done ?? 0 })}`}
        {(tot.related_skipped ?? 0) > 0 && ` ${t("tools.relatedSkippedN", { n: tot.related_skipped ?? 0 })}`}
      </p>
      <label className="flex items-center gap-2 text-xs">
        <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> {t("tools.alsoShowThe")}
      </label>
      <ul className="max-h-96 divide-y divide-zinc-100 overflow-auto rounded border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {rows.map((f, i) => (
          <li key={i} className="flex flex-wrap items-start gap-2 px-2 py-1">
            <Badge tone={f.status === "moved" ? "ok" : f.status === "failed" ? "error" : "warn"}>{t.dyn("restructureStatus", f.status, t("tools.notDone"))}</Badge>
            <span className="min-w-0 flex-1 break-all font-mono">
              {f.from} <ArrowRight size={12} aria-hidden className="inline" /> {f.to}
              {f.error && <span className="ml-2 font-sans text-red-700 dark:text-red-400">{t.msg(f.error)}</span>}
            </span>
          </li>
        ))}
        {rows.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">{t("tools.noEntriesTo")}</li>}
      </ul>
    </div>
  );
}

/** "Applica struttura" (DESIGN 14.7): reorganise a folder under the export roots with a template. */
export function RestructurePanel() {
  const t = useT();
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
  // the template starts as the FLAC template of the first export profile, until the user picks or types another one
  const defaulted = useRef(false);
  useEffect(() => {
    if (defaulted.current) return;
    const first = choices.find((c) => c.value.endsWith(":flac"));
    if (!first) return;
    defaulted.current = true;
    setSource(first.value);
    setTemplate(first.template);
  }, [choices]);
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
    if (d.preview_error) toast(tMsg(d.preview_error), "error");
    else if (d.preview_cancelled) toast(t("tools.analysisStopped"), "info");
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
      toast(t("tools.applyStartedOn", { n: r.total }), "info");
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
        title={t("tools.folderAndTemplate")}
        subtitle={t("tools.chooseAFolder")}
      >
        <div className="flex flex-wrap items-center gap-2">
          <Button icon={FolderOpen} onClick={() => setPicker(true)} disabled={running}>
            {t("tools.chooseFolder")}
          </Button>
          <span className="min-w-0 break-all font-mono text-xs" data-testid="restructure-path">
            {path || t("tools.noFolderChosen")}
          </span>
        </div>
        <Field label={t("common.template")}>
          <select
            className="select w-auto max-w-full"
            aria-label={t("tools.templateOfA")}
            value={source}
            onChange={(e) => {
              defaulted.current = true;
              setSource(e.target.value);
              const c = choices.find((x) => x.value === e.target.value);
              if (c) setTemplate(c.template);
              clear();
            }}
          >
            <option value="custom">{t("tools.templateWrittenHere")}</option>
            {choices.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("common.pathTemplate")} hint={t("tools.thePathIs")}>
          <textarea
            className={`input font-mono ${tplError ? "!border-red-500" : ""}`}
            rows={2}
            spellCheck={false}
            value={template}
            aria-label={t("common.pathTemplate")}
            onChange={(e) => {
              defaulted.current = true;
              setTemplate(e.target.value);
              setSource("custom");
              clear();
            }}
          />
        </Field>
        <TemplateFunctionsHelp />
        {tplError && (
          <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900 dark:border-red-800 dark:bg-red-950/40 dark:text-red-200">
            <div>
              {t.msg(tplError.message)} ({t("export.position", { n: tplError.position })})
            </div>
            <pre className="font-mono text-xs">
              {debounced}
              {"\n"}
              {" ".repeat(tplError.position)}^
            </pre>
          </div>
        )}
        <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="restructure-preview-hint">
          {t("tools.previewFromFolder")}
        </p>
        <div>
          <Button variant="primary" icon={Search} disabled={!canAnalyze} onClick={() => analyze.mutate()} data-testid="restructure-analyze">
            {analyze.isPending || waiting ? t("common.analysing") : t("tools.analyseFolder")}
          </Button>
        </div>
      </Section>

      {pv && !running && (
        <Section
          step={2}
          title={t("common.preview")}
          subtitle={t("tools.oldPathNew")}
          actions={
            <Button variant="primary" icon={Wand2} disabled={files.length === 0 || start.isPending} onClick={() => setConfirm(true)} data-testid="restructure-apply">
              {t("tools.applyToN", { n: files.length })}
            </Button>
          }
        >
          <Preview pv={pv} off={off} setOff={setOff} />
        </Section>
      )}

      {running && st.data && (
        <Section title={st.data.phase === "scan" ? t("tools.folderAnalysisIn") : t("tools.applyStructureIn")}>
          <Progress
            size="sm"
            done={st.data.done}
            total={st.data.total}
            label={st.data.phase === "scan" ? t("tools.folderAnalysis") : t("tools.applyStructure")}
            detail={st.data.phase === "scan" ? t("common.filesRead", { count: `${st.data.done}${st.data.total ? `/${st.data.total}` : ""}` }) : `${st.data.done}/${st.data.total}`}
          />
          <div>
            <Button icon={Square} onClick={() => stop.mutate()} disabled={stop.isPending}>
              {t("common.stop")}
            </Button>
          </div>
        </Section>
      )}

      {report.data && !running && (
        <Section title={t("tools.report")}>
          <Report rep={report.data} />
        </Section>
      )}

      <ConfirmDialog
        open={confirm}
        title={t("tools.moveTheFiles")}
        message={
          <>
            {t.rich("tools.moveConfirmMessage", { files: t("tools.audioFilesN", { n: files.length }), path: <span className="break-all font-mono">{path}</span> })}
          </>
        }
        confirmLabel={t("tools.moveFilesN", { n: files.length })}
        busy={start.isPending}
        onConfirm={() => start.mutate()}
        onCancel={() => setConfirm(false)}
      />
      <ExportFolderPicker
        open={picker}
        initial={path}
        title={t("tools.folderToReorganise")}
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

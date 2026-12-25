import { Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, ChevronDown, ChevronRight, Download, FolderOpen, Search, Square, Wand2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { DESTINATIONS, type ExportProfile, type RestructureAlbum, type RestructureFile, type RestructurePreview, type RestructureReport, type RestructureRequest, type RestructureRoot, destLabel } from "../api/types";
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

type RootName = (r: RestructureRoot) => string;
const isTags = (f: RestructureFile) => f.kind === "tags";

function TagChanges({ f }: { f: RestructureFile }) {
  const t = useT();
  return (
    <ul className="mt-0.5 space-y-0.5 text-zinc-600 dark:text-zinc-400" data-testid="restructure-tag-changes">
      {(f.changes ?? []).map((c, i) => (
        <li key={i} className="break-all font-mono">
          <span className="font-sans">{t.dyn("tagOp", c.op)}</span> {c.key}
          {c.op === "change" && (
            <>
              : {c.from} <ArrowRight size={12} aria-hidden className="inline" /> <span className="text-indigo-700 dark:text-indigo-300">{c.to}</span>
            </>
          )}
          {c.op === "add" && c.to != null && <>: <span className="text-indigo-700 dark:text-indigo-300">{c.to}</span></>}
          {c.op === "remove" && c.from != null && <>: {c.from}</>}
        </li>
      ))}
      {(f.more ?? 0) > 0 && <li className="font-sans">{t("tools.moreChangesN", { n: f.more ?? 0 })}</li>}
      {f.cover_changed && <li className="font-sans">{t("tools.coverChanged")}</li>}
    </ul>
  );
}

function AlbumRow({ album, off, setOff, showAll, rootName }: { album: RestructureAlbum; off: Set<string>; setOff: (ids: string[], on: boolean) => void; showAll: boolean; rootName: RootName }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const ids = album.files.flatMap((f) => (f.id ? [f.id] : []));
  const selected = ids.filter((i) => !off.has(i)).length;
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (box.current) box.current.indeterminate = selected > 0 && selected < ids.length;
  }, [selected, ids.length]);
  const rows = album.files.filter((f) => showAll || f.kind !== "uptodate");
  return (
    <li data-testid="restructure-album">
      <div className="flex flex-wrap items-center gap-2 px-3 py-1.5 text-sm">
        <input ref={box} type="checkbox" checked={ids.length > 0 && selected === ids.length} disabled={ids.length === 0} onChange={(e) => setOff(ids, e.target.checked)} aria-label={t("tools.selectAlbumNamed", { name: t.msg(album.label) })} />
        <button className="inline-flex min-w-0 items-center gap-1 text-left font-medium hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
          <span className="truncate">{t.msg(album.label)}</span>
        </button>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">
          {t("tools.selectedOfItems", { selected, n: ids.length })}
          {album.related.length > 0 && ` · ${t("tools.relatedFilesN", { n: album.related.length })}`}
        </span>
      </div>
      {open && (
        <ul className="space-y-1 px-3 pb-2 pl-10 text-xs">
          {rows.map((f, i) => (
            <li key={f.id ?? `${f.kind}-${f.root}-${f.path}-${i}`} className={`flex items-start gap-2 ${f.kind === "uptodate" ? "text-zinc-500 dark:text-zinc-400" : ""}`} data-testid="restructure-file">
              {f.id ? <input type="checkbox" className="mt-0.5" checked={!off.has(f.id)} onChange={(e) => setOff([f.id!], e.target.checked)} aria-label={t("tools.selectNamed", { name: f.from ?? f.path ?? "" })} /> : <Check size={14} className="mt-0.5 shrink-0" aria-hidden />}
              <span className="min-w-0 break-all font-mono">
                {f.root && <Badge tone={isTags(f) ? "info" : "neutral"}>{rootName(f.root)}</Badge>}{" "}
                {isTags(f) && <Badge tone="info">{t("tools.tagsBadge")}</Badge>}
                {f.kind === "uptodate" && <Badge>{t("tools.upToDate")}</Badge>}{" "}
                {f.kind === "tags" || f.kind === "uptodate" ? (
                  <>
                    {f.path}
                    {f.paired && <span className="ml-2 font-sans text-zinc-500 dark:text-zinc-400">{t.dyn("pairedBy", f.paired)}</span>}
                  </>
                ) : (
                  <>
                    {f.from} <ArrowRight size={12} aria-hidden className="inline" /> <span className="text-indigo-700 dark:text-indigo-300">{f.to}</span>
                  </>
                )}
                {isTags(f) && <TagChanges f={f} />}
              </span>
            </li>
          ))}
          {album.related.map((r) => (
            <li key={`${r.root ?? ""}${r.from}`} className="flex items-start gap-2 text-zinc-600 dark:text-zinc-400">
              <Badge tone={r.skip ? "warn" : "neutral"}>{KIND_LABEL[r.kind]}</Badge>
              <span className="min-w-0 break-all font-mono">
                {r.root && <Badge>{rootName(r.root)}</Badge>} {r.from} <ArrowRight size={12} aria-hidden className="inline" /> {r.to}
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
    <div className="rounded-chip border border-zinc-200 dark:border-zinc-800">
      <button className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
        {title} <Badge tone={tone}>{count}</Badge>
      </button>
      {open && <ul className="max-h-72 space-y-1 overflow-auto px-3 pb-2 text-xs">{children}</ul>}
    </div>
  );
}

/** Counts of the selected items: file tag writes and moves (every plain entry of the single-folder mode is a move). */
export function selectionCounts(pv: RestructurePreview, off: Set<string>) {
  let tags = 0;
  let moves = 0;
  for (const a of pv.albums)
    for (const f of a.files) {
      if (!f.id || off.has(f.id)) continue;
      if (isTags(f)) tags++;
      else moves++;
    }
  return { tags, moves };
}

function Preview({ pv, off, setOff, rootName }: { pv: RestructurePreview; off: Set<string>; setOff: (ids: string[], on: boolean) => void; rootName: RootName }) {
  const t = useT();
  const tot = pv.totals;
  const [showAll, setShowAll] = useState(false);
  const profile = pv.mode === "profile";
  // the chips follow the selection: only the checked files, the albums they belong to and those albums' related files
  const picked = pv.albums.filter((a) => a.files.some((f) => f.id && !off.has(f.id)));
  const { tags: nTags, moves: nFiles } = selectionCounts(pv, off);
  const nRelated = picked.reduce((n, a) => n + a.related.length, 0);
  const albums = showAll ? pv.albums : pv.albums.filter((a) => a.files.some((f) => f.id) || a.related.length > 0);
  const where = (r?: RestructureRoot) => (r ? `${rootName(r)} · ` : "");
  return (
    <div className="space-y-3" data-testid="restructure-preview">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {profile && pv.update_tags && <Badge tone={nTags ? "info" : "neutral"} data-testid="restructure-chip-tags">{t("tools.tagsToWriteN", { n: nTags })}</Badge>}
        {(!profile || pv.apply_structure) && <Badge tone={nFiles ? "info" : "neutral"} data-testid="restructure-chip-files">{t("tools.filesToMoveN", { n: nFiles })}</Badge>}
        <Badge>{t("count.album", { n: picked.length })}</Badge>
        {(!profile || pv.apply_structure) && <Badge>{t("tools.relatedFilesN", { n: nRelated })}</Badge>}
        {profile && pv.update_tags && <Badge>{t("tools.upToDateN", { n: tot.tags_uptodate ?? 0 })}</Badge>}
        {(!profile || pv.apply_structure) && <Badge>{t("tools.inPlaceN", { n: tot.in_place })}</Badge>}
        {(tot.unmatched ?? 0) > 0 && <Badge tone="warn">{t("tools.unmatchedN", { n: tot.unmatched ?? 0 })}</Badge>}
        {(tot.flacs_without ?? 0) > 0 && <Badge tone="warn">{t("tools.flacsWithoutN", { n: tot.flacs_without ?? 0 })}</Badge>}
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
      {profile && (
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} data-testid="restructure-show-all" /> {t("tools.showEverything")}
        </label>
      )}
      {albums.length === 0 ? (
        <p className="text-sm text-zinc-500 dark:text-zinc-400">{profile ? t("tools.nothingToDo") : t("tools.nothingToMove")}</p>
      ) : (
        <ul className="max-h-[32rem] divide-y divide-zinc-100 overflow-auto rounded-chip border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
          {albums.map((a) => (
            <AlbumRow key={a.key} album={a} off={off} setOff={setOff} showAll={showAll} rootName={rootName} />
          ))}
        </ul>
      )}
      <Excluded title={t("tools.unmatchedFiles")} count={tot.unmatched ?? 0} tone="warn">
        {(pv.unmatched ?? []).map((u) => (
          <li key={`${u.root}${u.path}`}>
            <span className="break-all font-mono">{where(u.root)}{u.path}</span>
            <span className="block text-amber-700 dark:text-amber-400">{t.msg(u.reason)}</span>
          </li>
        ))}
      </Excluded>
      <Excluded title={t("tools.flacsWithout")} count={tot.flacs_without ?? 0} tone="warn">
        {(pv.flacs_without ?? []).map((u) => (
          <li key={`${u.root}${u.path}`} className="break-all font-mono">
            {where(u.root)}{u.path}
          </li>
        ))}
      </Excluded>
      <Excluded title={t("tools.alreadyInPlace")} count={tot.in_place} tone="neutral">
        {pv.in_place.map((p) => {
          const path = typeof p === "string" ? p : p.path;
          const root = typeof p === "string" ? undefined : p.root;
          return (
            <li key={`${root ?? ""}${path}`} className="break-all font-mono">
              {where(root)}{path}
            </li>
          );
        })}
      </Excluded>
      <Excluded title={t("tools.missingTemplateVariables")} count={tot.missing} tone="warn">
        {pv.missing.map((m) => (
          <li key={`${m.root ?? ""}${m.path}`}>
            <span className="break-all font-mono">{where(m.root)}{m.path}</span>
            <span className="block text-amber-700 dark:text-amber-400">{m.reasons.map((r) => t.msg(r)).join("; ")}</span>
          </li>
        ))}
      </Excluded>
      <Excluded title={t("tools.conflicts")} count={tot.conflicts} tone="error">
        {pv.conflicts.map((c) => (
          <li key={`${c.root ?? ""}${c.path}`}>
            <span className="break-all font-mono">
              {where(c.root)}{c.path} <ArrowRight size={12} aria-hidden className="inline" /> {c.to}
            </span>
            <span className="block text-red-700 dark:text-red-400">{t.msg(c.reason)}</span>
          </li>
        ))}
      </Excluded>
      <Excluded title={t("tools.unreadableFiles2")} count={tot.unreadable} tone="error">
        {pv.unreadable.map((u) => (
          <li key={`${u.root ?? ""}${u.path}`} className="break-all font-mono">
            {where(u.root)}{u.path} <span className="font-sans text-red-700 dark:text-red-400">{t.msg(u.error)}</span>
          </li>
        ))}
      </Excluded>
    </div>
  );
}

function Report({ rep, rootName }: { rep: RestructureReport; rootName: RootName }) {
  const t = useT();
  const tot = rep.totals;
  const bad = (tot.failed ?? 0) + (tot.related_failed ?? 0) + (tot.tags_failed ?? 0);
  const [all, setAll] = useState(false);
  const rows = all ? rep.files : rep.files.filter((f) => f.status !== "moved" && f.status !== "written");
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
      {rep.mode === "profile" && (
        <p className="text-sm" data-testid="restructure-tags-totals">
          {t("tools.tagsWrittenN", { n: tot.tags_written ?? 0 })}
          {(tot.tags_failed ?? 0) > 0 && ` ${t("tools.tagsFailedN", { n: tot.tags_failed ?? 0 })}`}
          {(tot.tags_not_done ?? 0) > 0 && ` ${t("tools.notDoneN", { n: tot.tags_not_done ?? 0 })}`}
        </p>
      )}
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
      <ul className="max-h-96 divide-y divide-zinc-100 overflow-auto rounded-chip border border-zinc-200 text-xs dark:divide-zinc-800 dark:border-zinc-800">
        {rows.map((f, i) => (
          <li key={i} className="flex flex-wrap items-start gap-2 px-2 py-1">
            <Badge tone={f.status === "moved" || f.status === "written" ? "ok" : f.status === "failed" ? "error" : "warn"}>{t.dyn("restructureStatus", f.status, t("tools.notDone"))}</Badge>
            <span className="min-w-0 flex-1 break-all font-mono">
              {f.root && <Badge>{rootName(f.root)}</Badge>}{" "}
              {f.kind === "tags" ? (
                <>
                  <Badge tone="info">{t("tools.tagsBadge")}</Badge> {f.from}
                </>
              ) : (
                <>
                  {f.from} <ArrowRight size={12} aria-hidden className="inline" /> {f.to}
                </>
              )}
              {f.error && <span className="ml-2 font-sans text-red-700 dark:text-red-400">{t.msg(f.error)}</span>}
            </span>
          </li>
        ))}
        {rows.length === 0 && <li className="px-2 py-2 text-zinc-500 dark:text-zinc-400">{t("tools.noEntriesTo")}</li>}
      </ul>
    </div>
  );
}

type DerivedDest = Exclude<RestructureRoot, "flac">;
interface Row {
  on: boolean;
  path: string;
  /** the user chose or edited it: the prefill leaves it alone */
  touched: boolean;
}
const DERIVED: DerivedDest[] = ["mp3", "opus", "flac_lite"];
const PREVIEW_PHASES = ["scan", "pair", "plan"];
const EMPTY_ROW: Row = { on: false, path: "", touched: false };

/** "Apply structure and tags" (DESIGN 18.3): bring the derived files of the export (MP3, Phone, Reduced FLAC) up to
 * date from the processed FLACs, and/or reorganise the folders by the profile's templates. The advanced mode keeps
 * the old tool: one folder, a template typed by the user, tags read from the files themselves. */
export function RestructurePanel() {
  const t = useT();
  const qc = useQueryClient();
  const [picker, setPicker] = useState<null | "flac" | DerivedDest | "custom">(null);
  const [profileId, setProfileId] = useState<number | null>(null);
  const [flacPath, setFlacPath] = useState("");
  const [rows, setRows] = useState<Record<DerivedDest, Row>>({ mp3: EMPTY_ROW, opus: EMPTY_ROW, flac_lite: EMPTY_ROW });
  const [updateTags, setUpdateTags] = useState(true);
  const [applyStructure, setApplyStructure] = useState(false);
  const [custom, setCustom] = useState(false);
  const [path, setPath] = useState("");
  const [source, setSource] = useState("custom");
  const [template, setTemplate] = useState(DEFAULT_TEMPLATE);
  const [pv, setPv] = useState<RestructurePreview | null>(null);
  const [off, setOffState] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState(false);

  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const profile: ExportProfile | undefined = profiles.data?.find((p) => p.id === profileId) ?? undefined;
  useEffect(() => {
    if (profileId === null && profiles.data?.length) setProfileId(profiles.data[0]!.id);
  }, [profiles.data, profileId]);
  const rootName: RootName = (r) => destLabel(r, undefined, r === "opus" ? profile?.opus : undefined);
  const choices = useMemo(
    () =>
      (profiles.data ?? []).flatMap((p) =>
        DESTINATIONS.map((d) => ({ value: `${p.id}:${d}`, label: `${p.name} · ${destLabel(d, undefined, d === "opus" ? p.opus : undefined)}`, template: p[d].template })),
      ),
    [profiles.data],
  );
  // the custom template starts as the FLAC template of the first export profile, until the user picks or types another one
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
  const check = useQuery({ queryKey: ["restructure-template-check", debounced], queryFn: () => api.restructureTemplateCheck(debounced), retry: false, enabled: custom });
  const tplError = custom && check.data && !check.data.ok ? check.data.error : null;
  const tplEmpty = !template.trim();

  // each derived folder starts as the profile's base path of that destination + the path the FLAC folder has inside
  // the FLAC base path, when that folder exists; a folder the user chose or edited is left alone
  useEffect(() => {
    if (!profile || !flacPath) return;
    let live = true;
    const base = profile.flac.base_path.replace(/\/+$/, "");
    const rel = base && (flacPath === base || flacPath.startsWith(`${base}/`)) ? flacPath.slice(base.length) : null;
    for (const d of DERIVED) {
      const dbase = profile[d].base_path.replace(/\/+$/, "");
      if (!profile[d].enabled || !dbase || rel === null) {
        setRows((r) => (r[d].touched ? r : { ...r, [d]: EMPTY_ROW }));
        continue;
      }
      const candidate = `${dbase}${rel}`;
      api
        .exportFolders(candidate, "export")
        .then(() => live && setRows((r) => (r[d].touched ? r : { ...r, [d]: { on: true, path: candidate, touched: false } })))
        .catch(() => live && setRows((r) => (r[d].touched ? r : { ...r, [d]: EMPTY_ROW })));
    }
    return () => {
      live = false;
    };
  }, [profile, flacPath]);
  const enabledDests = profile ? DERIVED.filter((d) => profile[d].enabled) : [];
  const derived = enabledDests.filter((d) => rows[d].on && rows[d].path);
  const hasDerived = derived.length > 0;
  const tagsOn = updateTags && hasDerived;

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
  const request = (): RestructureRequest =>
    custom
      ? { path, template }
      : { profile_id: profileId!, flac_path: flacPath, derived: derived.map((d) => ({ destination: d, path: rows[d].path })), update_tags: tagsOn, apply_structure: applyStructure };
  // the preview is a background job: start it, then fetch the plan when the job has finished
  const [waiting, setWaiting] = useState(false);
  const analyze = useMutation({
    mutationFn: () => api.restructurePreview(request()),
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
  const ids = pv ? pv.albums.flatMap((a) => a.files.flatMap((f) => (f.id ? [f.id] : []))).filter((i) => !off.has(i)) : [];
  const counts = pv ? selectionCounts(pv, off) : { tags: 0, moves: 0 };
  const start = useMutation({
    mutationFn: () => api.restructureStart({ ...request(), token: pv!.token, ...(custom ? { files: ids } : { items: ids }) }),
    onSuccess: (r) => {
      setConfirm(false);
      clear();
      toast(t("tools.applyStartedOn", { n: r.total }), "info");
      void qc.invalidateQueries({ queryKey: ["restructure"] });
    },
    onError: (e) => {
      setConfirm(false);
      toast(errMsg(e), "error");
      if (/anteprima|preview/i.test(errMsg(e))) analyze.mutate(); // the tree changed: new scan job
    },
  });
  const stop = useMutation({ mutationFn: api.restructureCancel, onSuccess: () => void qc.invalidateQueries({ queryKey: ["restructure"] }) });
  const resume = useMutation({
    mutationFn: api.restructurePlan,
    onSuccess: plan => {
      if (plan.mode === "profile") {
        const previous = profiles.data?.find(p => p.name === plan.profile);
        if (!previous) return toast(t("be.export.profile_not_found"), "error");
        const restored = { mp3: EMPTY_ROW, opus: EMPTY_ROW, flac_lite: EMPTY_ROW };
        for (const dest of DERIVED) {
          const folder = plan.roots?.find(r => r.name === dest);
          if (folder && !previous[dest].enabled) return toast(t("be.restructure.stale"), "error");
          restored[dest] = { path: folder?.path ?? "", on: !!folder, touched: true };
        }
        setCustom(false);
        setProfileId(previous.id);
        setFlacPath(plan.root);
        setRows(restored);
        setUpdateTags(!!plan.update_tags);
        setApplyStructure(!!plan.apply_structure);
      } else {
        defaulted.current = true;
        setCustom(true);
        setPath(plan.root);
        setSource("custom");
        setTemplate(plan.template);
      }
      // The server holds the analysis. It has no record of another client's exclusions.
      setConfirm(false);
      setOffState(new Set(plan.albums.flatMap(a => a.files.flatMap(f => f.id ? [f.id] : []))));
      setPv(plan);
    },
    onError: e => toast(errMsg(e), "error"),
  });
  const idle = !running && !analyze.isPending && !waiting && !resume.isPending;
  const canAnalyze = idle && (custom ? !!path && !tplEmpty && !tplError : profileId !== null && !!flacPath && (tagsOn || applyStructure));
  const phase = st.data?.phase;
  const previewing = !!phase && PREVIEW_PHASES.includes(phase);
  const phaseLabel = phase === "scan" ? t("tools.folderAnalysis") : phase === "pair" ? t("tools.pairingFiles") : phase === "plan" ? t("tools.comparingTags") : phase === "tags" ? t("tools.writingTags") : t("tools.movingFiles");
  const setRow = (d: DerivedDest, patch: Partial<Row>) => {
    setRows((r) => ({ ...r, [d]: { ...r[d], ...patch, touched: true } }));
    clear();
  };
  const pickerOpen = picker !== null;
  const pickerInitial = picker === "flac" ? flacPath : picker === "custom" ? path : picker ? rows[picker].path || (profile ? profile[picker].base_path : "") : "";

  return (
    <div className="space-y-4" data-testid="restructure-panel">
      {custom ? (
        <Section step={1} title={t("tools.folderAndTemplate")} subtitle={t("tools.chooseAFolder")}>
          <div className="flex flex-wrap items-center gap-2">
            <Button icon={FolderOpen} onClick={() => setPicker("custom")} disabled={running}>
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
            <div role="alert" className="rounded-control border border-red-300 bg-red-50 p-2 text-sm text-red-900 dark:border-red-800 dark:bg-red-950/40 dark:text-red-200">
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
        </Section>
      ) : (
        <>
          <Section step={1} title={t("tools.foldersStep")} subtitle={t("tools.foldersHint")}>
            <Field label={t("tools.exportProfile")}>
              <select className="select w-auto max-w-full" aria-label={t("tools.exportProfile")} value={profileId ?? ""} onChange={(e) => (setProfileId(Number(e.target.value)), clear())} disabled={running} data-testid="restructure-profile">
                {(profiles.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={t("tools.processedFlacFolder")}>
              <div className="flex flex-wrap items-center gap-2">
                <Button icon={FolderOpen} onClick={() => setPicker("flac")} disabled={running} data-testid="restructure-flac-choose">
                  {t("tools.chooseFolder")}
                </Button>
                <span className="min-w-0 break-all font-mono text-xs" data-testid="restructure-flac-path">
                  {flacPath || t("tools.noFolderChosen")}
                </span>
              </div>
            </Field>
            <Field label={t("tools.derivedFolders")} hint={t("tools.derivedHint")}>
              <div className="space-y-2">
                {enabledDests.length === 0 && <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("tools.noDerivedDest")}</p>}
                {profiles.data && !enabledDests.length && <Link className="link text-sm" to="/settings" search={{ tab: "export", section: "profiles" }}>{t("tools.configureProfile")}</Link>}
                {enabledDests.map((d) => (
                  <div key={d} className="flex flex-wrap items-center gap-2" data-testid={`restructure-derived-${d}`}>
                    <label className="flex min-w-32 items-center gap-2 text-sm">
                      <input type="checkbox" checked={rows[d].on} onChange={(e) => setRow(d, { on: e.target.checked })} aria-label={t("tools.includeNamed", { name: rootName(d) })} />
                      {rootName(d)}
                    </label>
                    <Button icon={FolderOpen} onClick={() => setPicker(d)} disabled={running}>
                      {t("tools.chooseFolder")}
                    </Button>
                    <span className="min-w-0 break-all font-mono text-xs">{rows[d].path || t("tools.noFolderChosen")}</span>
                  </div>
                ))}
              </div>
            </Field>
          </Section>
          <Section step={2} title={t("tools.whatToDo")}>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={tagsOn} disabled={!hasDerived} onChange={(e) => (setUpdateTags(e.target.checked), clear())} data-testid="restructure-update-tags" />
              <span>
                {t("tools.updateTags")}
                <span className="block text-xs text-zinc-500 dark:text-zinc-400">{hasDerived ? t("tools.updateTagsHint") : t("tools.needsDerived")}</span>
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={applyStructure} onChange={(e) => (setApplyStructure(e.target.checked), clear())} data-testid="restructure-apply-structure" />
              <span>
                {t("tools.applyFolderStructure")}
                <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t("tools.applyFolderStructureHint")}</span>
              </span>
            </label>
          </Section>
        </>
      )}
      <details className="rounded-chip border border-zinc-200 px-3 py-2 text-sm dark:border-zinc-800" data-testid="restructure-advanced" open={custom}>
        <summary className="cursor-pointer font-medium">{t("tools.advanced")}</summary>
        <label className="mt-2 flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={custom} disabled={running} onChange={(e) => (setCustom(e.target.checked), clear())} data-testid="restructure-custom" />
          <span>
            {t("tools.customOnSingle")}
            <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t("tools.customOnSingleHint")}</span>
          </span>
        </label>
      </details>
      <div className="flex flex-wrap gap-2">
        {st.data?.has_preview && !pv && !running && !waiting &&
          <Button data-testid="restructure-resume" disabled={!idle || !profiles.data} onClick={() => resume.mutate()}>{t("reviews.resume")}</Button>}
        <Button variant="primary" icon={Search} disabled={!canAnalyze} onClick={() => analyze.mutate()} data-testid="restructure-analyze">
          {analyze.isPending || waiting ? t("common.analysing") : custom ? t("tools.analyseFolder") : t("tools.analyseFolders")}
        </Button>
      </div>

      {pv && !running && (
        <Section
          step={custom ? 2 : 3}
          title={t("common.preview")}
          subtitle={pv.mode === "profile" ? t("tools.previewProfileHint") : t("tools.oldPathNew")}
          actions={
            <Button variant="primary" icon={Wand2} disabled={ids.length === 0 || start.isPending} onClick={() => setConfirm(true)} data-testid="restructure-apply">
              {t("tools.applyToItemsN", { n: ids.length })}
            </Button>
          }
        >
          {resume.data === pv && off.size > 0 && <div className="flex flex-wrap items-center gap-2 text-sm">
            {t("reviews.select")}
            <Button size="sm" data-testid="resume-select-all" onClick={() => setOffState(new Set())}>{t("workspace.selectAll")}</Button>
          </div>}
          <Preview pv={pv} off={off} setOff={setOff} rootName={rootName} />
        </Section>
      )}

      {running && st.data && (
        <Section title={previewing ? t("tools.folderAnalysisIn") : t("tools.applyStructureIn")}>
          <Progress
            size="sm"
            done={st.data.done}
            total={st.data.total}
            label={phaseLabel}
            detail={st.data.phase === "scan" ? t("common.filesRead", { count: `${st.data.done}${st.data.total ? `/${st.data.total}` : ""}` }) : st.data.total ? `${st.data.done}/${st.data.total}` : undefined}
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
          <Report rep={report.data} rootName={rootName} />
        </Section>
      )}

      <ConfirmDialog
        open={confirm}
        title={custom ? t("tools.moveTheFiles") : t("tools.applyConfirmTitle")}
        message={
          custom ? (
            <>{t.rich("tools.moveConfirmMessage", { files: t("tools.audioFilesN", { n: counts.moves }), path: <span className="break-all font-mono">{path}</span> })}</>
          ) : (
            <>{t.rich("tools.applyConfirmMessage", { tags: t("tools.tagsToWriteN", { n: counts.tags }), moves: t("tools.filesToMoveN", { n: counts.moves }), path: <span className="break-all font-mono">{flacPath}</span> })}</>
          )
        }
        confirmLabel={custom ? t("tools.moveFilesN", { n: counts.moves }) : t("tools.applyToItemsN", { n: ids.length })}
        busy={start.isPending}
        onConfirm={() => start.mutate()}
        onCancel={() => setConfirm(false)}
      />
      <ExportFolderPicker
        open={pickerOpen}
        initial={pickerInitial}
        title={picker === "custom" ? t("tools.folderToReorganise") : picker === "flac" ? t("tools.processedFlacFolder") : t("tools.folderOfNamed", { name: picker ? rootName(picker) : "" })}
        kind="export"
        onPick={(p) => {
          if (picker === "custom") setPath(p);
          else if (picker === "flac") setFlacPath(p);
          else if (picker) setRows((r) => ({ ...r, [picker]: { on: true, path: p, touched: true } }));
          setPicker(null);
          clear();
        }}
        onCancel={() => setPicker(null)}
      />
    </div>
  );
}

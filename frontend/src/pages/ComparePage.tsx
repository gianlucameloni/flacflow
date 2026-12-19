import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowUp, ChevronDown, ChevronRight, Download, Folder, FolderOutput, Library, type LucideIcon, Music, Square, Trash2, Upload } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { CompareRef, CompareWsTrack } from "../api/types";
import { AudioBadge, CompareDetail, MetadataBadge } from "../components/CompareDetail";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { toast } from "../components/Toast";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { PageHeader } from "../components/ui/PageHeader";
import { Section } from "../components/ui/Section";
import { Progress } from "../components/ui/Progress";
import { Spinner } from "../components/ui/Spinner";
import { usePersistentState } from "../hooks/usePersistentState";
import { fmtNumber, translate, useT } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const mb = (n: number) => (n >= 1048576 ? `${fmtNumber(n / 1048576, 1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
/** "3/12" (number/total) -> "3": the workspace notation is disc-track without totals */
const noTotal = (v: string) => v.split("/")[0]?.trim() ?? "";
const trackLabel = (t: { title: string; album: string; disc: string; track: string }) => `${t.album || "?"} · ${noTotal(t.disc) ? `${noTotal(t.disc)}-` : ""}${noTotal(t.track) || "?"} · ${t.title || translate("compare.untitled")}`;

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <Section step={n} title={title} testId={`cmp-step-${n}`} className="!space-y-0">
      <div className="pt-1">{children}</div>
    </Section>
  );
}

// ------------------------------------------------------------------ step 1: references

function ExportBrowser({ onAdd, busy, scope = "export" }: { onAdd: (paths: string[]) => void; busy: boolean; scope?: "export" | "reference" }) {
  const t = useT();
  const [path, setPath] = useState("");
  const [sel, setSel] = useState<Set<string>>(new Set());
  const q = useQuery({ queryKey: ["compare-browse", scope, path], queryFn: () => api.compareBrowse(path, scope), retry: false });
  useEffect(() => setSel(new Set()), [path]);
  const d = q.data;
  const toggle = (p: string) =>
    setSel((s) => {
      const n = new Set(s);
      if (n.has(p)) n.delete(p);
      else n.add(p);
      return n;
    });
  return (
    <div className="space-y-2" data-testid="cmp-browser">
      <p className="break-all font-mono text-xs text-zinc-500 dark:text-zinc-400" data-testid="cmp-browser-path">
        {path === "" ? (scope === "reference" ? t("compare.referenceFoldersRead") : t("compare.exportRootsRead")) : d?.path ?? path}
      </p>
      {q.error && <Alert tone="error">{q.error.message}</Alert>}
      <ul className="max-h-64 divide-y divide-zinc-100 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
        {path !== "" && (
          <li>
            <button className="w-full px-3 py-1.5 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60" onClick={() => setPath(d?.parent ?? "")}>
              <ArrowUp size={14} aria-hidden className="mr-1 inline" /> {d?.is_root ? t("common.allRoots") : t("common.upOneLevel")}
            </button>
          </li>
        )}
        {(d?.entries ?? []).map((e) => (
          <li key={e.path} className="flex items-center gap-2 px-3 py-1 text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60">
            {path !== "" && <input type="checkbox" aria-label={t("tools.selectNamed", { name: e.name })} checked={sel.has(e.path)} onChange={() => toggle(e.path)} />}
            {e.dir ? (
              <button className="min-w-0 flex-1 truncate text-left" onClick={() => setPath(e.path)}>
                <Folder size={14} aria-hidden className="mr-1 inline" /> {e.name}
              </button>
            ) : (
              <span className="min-w-0 flex-1 truncate">
                <Music size={14} aria-hidden className="mr-1 inline" /> {e.name}
              </span>
            )}
            {!e.dir && <span className="text-xs text-zinc-500 dark:text-zinc-400">{mb(e.size)}</span>}
          </li>
        ))}
        {d && d.entries.length === 0 && <li className="px-3 py-2 text-sm text-zinc-500 dark:text-zinc-400">{t("compare.noMp3Flac")}</li>}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy || sel.size === 0} onClick={() => onAdd([...sel])} data-testid="cmp-add-selected">
          {t("compare.addSelected", { n: sel.size })}
        </Button>
        {path !== "" && d && !d.is_root && (
          <Button disabled={busy || !d.entries.some((x) => !x.dir)} title={d.entries.some((x) => !x.dir) ? undefined : t("compare.theFolderContains")} onClick={() => onAdd([d.path])} data-testid="cmp-add-folder">
            {t("compare.addThisWhole")}
          </Button>
        )}
      </div>
    </div>
  );
}

type RefSource = "reference" | "export" | "upload";

/** Step 1 chooser: where the files to compare come from. One card per source, one panel below. */
function SourceCards({ value, onChange, items }: { value: RefSource; onChange: (v: RefSource) => void; items: { value: RefSource; icon: LucideIcon; title: string; hint: string; disabled?: boolean }[] }) {
  const t = useT();
  return (
    <div role="radiogroup" aria-label={t("compare.whereAreThe")} className="grid grid-cols-1 gap-2 sm:grid-cols-3" data-testid="cmp-source">
      {items.map((it) => {
        const active = it.value === value;
        const Icon = it.icon;
        return (
          <button
            key={it.value}
            type="button"
            role="radio"
            aria-checked={active}
            disabled={it.disabled}
            onClick={() => onChange(it.value)}
            data-testid={`cmp-source-${it.value}`}
            className={`flex items-start gap-3 rounded-lg border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${
              active ? "border-indigo-500 bg-indigo-50 ring-1 ring-indigo-500 dark:bg-indigo-950/30" : "border-zinc-200 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/60"
            }`}
          >
            <Icon size={20} aria-hidden className={`mt-0.5 shrink-0 ${active ? "text-indigo-600 dark:text-indigo-400" : "text-zinc-500"}`} />
            <span className="min-w-0">
              <span className="block text-sm font-medium">{it.title}</span>
              <span className="block wrap-anywhere text-xs text-zinc-500 dark:text-zinc-400">{it.hint}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}

function DropZone({ onFiles, busy }: { onFiles: (f: File[]) => void; busy: boolean }) {
  const t = useT();
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  return (
    <div
      data-testid="cmp-dropzone"
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        onFiles([...e.dataTransfer.files]);
      }}
      className={`flex h-full min-h-40 flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-4 text-center text-sm ${over ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-950/30" : "border-zinc-300 dark:border-zinc-700"}`}
    >
      <p>{t("compare.dropMp3Flac")}</p>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("compare.or")}</p>
      <Button icon={Upload} disabled={busy} onClick={() => input.current?.click()}>
        {t("common.chooseFile")}
      </Button>
      <input ref={input} type="file" multiple accept=".mp3,.flac,.opus,.m4a,audio/mpeg,audio/flac,audio/ogg,audio/opus,audio/mp4,audio/x-m4a" className="hidden" data-testid="cmp-file-input" onChange={(e) => onFiles([...(e.target.files ?? [])])} />
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("compare.max300Mb")}</p>
    </div>
  );
}

// ------------------------------------------------------------------ step 2: matching

function TrackPicker({ tracks, value, onPick }: { tracks: CompareWsTrack[]; value: CompareWsTrack | undefined; onPick: (id: number | null) => void }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const shown = useMemo(() => {
    const t = text.trim().toLowerCase();
    const list = t ? tracks.filter((x) => `${x.album} ${x.artist} ${x.title} ${x.track}`.toLowerCase().includes(t)) : tracks;
    return list.slice(0, 60);
  }, [tracks, text]);
  return (
    <div className="relative min-w-64">
      <input
        className="input"
        data-testid="cmp-track-search"
        placeholder={t("compare.searchTrack")}
        value={open ? text : value ? trackLabel(value) : ""}
        onFocus={() => {
          setOpen(true);
          setText("");
        }}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
      />
      {open && (
        <ul className="absolute z-30 mt-1 max-h-64 w-[28rem] max-w-[80vw] overflow-auto rounded-md border border-zinc-200 bg-white text-sm shadow-lg dark:border-zinc-700 dark:bg-zinc-900">
          <li>
            <button className="w-full px-3 py-1.5 text-left text-zinc-500 dark:text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800" onMouseDown={() => onPick(null)}>
              {t("compare.noMatch")}
            </button>
          </li>
          {shown.map((t) => (
            <li key={t.id}>
              <button className="w-full px-3 py-1.5 text-left hover:bg-zinc-100 dark:hover:bg-zinc-800" onMouseDown={() => onPick(t.id)} data-track-option={t.id}>
                {trackLabel(t)} <span className="text-xs text-zinc-500 dark:text-zinc-400">{t.artist}</span>
              </button>
            </li>
          ))}
          {shown.length === 0 && <li className="px-3 py-2 text-zinc-500 dark:text-zinc-400">{t("compare.noResults")}</li>}
        </ul>
      )}
    </div>
  );
}

function Confidence({ v }: { v: number }) {
  const tone = v >= 0.85 ? "bg-green-500" : v >= 0.5 ? "bg-amber-500" : "bg-red-500";
  return (
    <div className="flex items-center gap-2" title={`${Math.round(v * 100)}%`}>
      <div className="h-1.5 w-16 overflow-hidden rounded bg-zinc-200 dark:bg-zinc-800">
        <div className={`h-full ${tone}`} style={{ width: `${Math.round(v * 100)}%` }} />
      </div>
      <span className="text-xs tabular-nums">{Math.round(v * 100)}%</span>
    </div>
  );
}

function MatchTable({ refs, tracks, disabled, onChange }: { refs: CompareRef[]; tracks: CompareWsTrack[]; disabled: boolean; onChange: () => void }) {
  const t = useT();
  const byId = useMemo(() => new Map(tracks.map((t) => [t.id, t])), [tracks]);
  const act = useMutation({
    mutationFn: (v: { id: string; body: { track_id?: number | null; included?: boolean; clear?: boolean } }) => api.compareMatch(v.id, v.body),
    onSuccess: onChange,
    onError: (e) => toast(errMsg(e), "error"),
  });
  const rm = useMutation({ mutationFn: (id: string) => api.compareRemove(id), onSuccess: onChange, onError: (e) => toast(errMsg(e), "error") });
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" data-testid="cmp-match-table">
        <thead className="text-left text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
          <tr>
            <th className="px-2 py-1">{t("compare.include")}</th>
            <th className="px-2 py-1">{t("compare.reference")}</th>
            <th className="px-2 py-1">{t("compare.fileTags")}</th>
            <th className="px-2 py-1">{t("compare.workspaceTrack")}</th>
            <th className="px-2 py-1">{t("compare.confidence")}</th>
            <th className="px-2 py-1">{t("compare.reason")}</th>
            <th className="px-2 py-1" />
          </tr>
        </thead>
        <tbody>
          {refs.map((r) => (
            <tr key={r.id} className="border-t border-zinc-100 dark:border-zinc-800" data-ref={r.id} data-included={r.included}>
              <td className="px-2 py-1.5">
                <input type="checkbox" aria-label={t("workspace.includeNamed", { name: r.name })} checked={r.included} disabled={disabled || r.track_id === null} onChange={(e) => act.mutate({ id: r.id, body: { included: e.target.checked } })} />
              </td>
              <td className="px-2 py-1.5">
                <div className="font-medium">{r.name}</div>
                <div className="text-xs text-zinc-500 dark:text-zinc-400">
                  <Badge>{r.format.toUpperCase()}</Badge> {mb(r.size)} · {r.kind === "upload" ? t("compare.uploadedWord") : r.display}
                </div>
              </td>
              <td className="px-2 py-1.5 text-xs">
                {trackLabel({ ...r.info, album: r.info.album || "—" })}
                <div className="text-zinc-500 dark:text-zinc-400">{r.duration.toFixed(1)} s</div>
              </td>
              <td className="px-2 py-1.5">
                <TrackPicker
                  tracks={tracks}
                  value={r.track_id !== null ? byId.get(r.track_id) : undefined}
                  onPick={(id) => act.mutate({ id: r.id, body: id === null ? { clear: true } : { track_id: id } })}
                />
              </td>
              <td className="px-2 py-1.5">
                <Confidence v={r.confidence} />
              </td>
              <td className="px-2 py-1.5 text-xs text-zinc-600 dark:text-zinc-400">
                {t.msg(r.reason)}
                {r.manual && <Badge className="ml-1">{t("compare.manual")}</Badge>}
              </td>
              <td className="px-2 py-1.5">
                <Button size="sm" icon={Trash2} disabled={disabled} onClick={() => rm.mutate(r.id)} aria-label={t("compare.removeNamed", { name: r.name })}>
                  {t("common.remove")}
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------ results

function Card({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: string }) {
  return (
    <div className="card px-4 py-3">
      <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{label}</div>
      <div className={`text-2xl font-semibold tabular-nums ${tone ?? ""}`}>{value}</div>
      {sub && <div className="text-xs text-zinc-500 dark:text-zinc-400">{sub}</div>}
    </div>
  );
}

function Results() {
  const t = useT();
  const q = useQuery({ queryKey: ["compare-report"], queryFn: api.compareReport });
  const [open, setOpen] = useState<string | null>(null);
  if (q.error) return <Alert tone="error">{q.error.message}</Alert>;
  const r = q.data;
  if (!r)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  const s = r.summary;
  const sgn = (v: number | null, u: string) => (v === null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)} ${u}`);
  const ac = s.audio_counts;
  const mc = s.metadata_counts;
  const tol = r.thresholds.snr_tolerance_db ?? 1;
  const snrTone = (v: number | null | undefined) => (v == null ? undefined : v > tol ? "text-green-700 dark:text-green-400" : v < -tol ? "text-red-700 dark:text-red-400" : undefined);
  return (
    <div className="space-y-4" data-testid="cmp-results">
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Card label={t("compare.tracksCompared")} value={String(s.tracks)} sub={t("compare.profileNamed", { name: r.profile.name })} />
        <Card label={t("compare.betterAudio")} value={`${ac.better}`} sub={t("compare.snrBeyondTolerance")} tone={ac.better > 0 ? "text-green-700 dark:text-green-400" : undefined} />
        <Card label={t("compare.sameAudio")} value={`${ac.same}`} sub={t("compare.withinTolerance")} />
        <Card label={t("compare.audioDifferences")} value={`${ac.different + ac.error}`} tone={ac.different + ac.error > 0 ? "text-red-700 dark:text-red-400" : undefined} />
        <Card label={t("compare.metadataDifferences")} value={`${mc.different}`} sub={t("compare.metaSub")} tone={mc.different > 0 ? "text-amber-700 dark:text-amber-400" : undefined} />
        <Card label={t("compare.fidelityAverageSnr")} value={sgn(s.mean_delta_snr_db, "dB")} tone={snrTone(s.mean_delta_snr_db)} sub={t("compare.meanSnrSub", { ref: s.mean_snr_ref_db ?? "—", ours: s.mean_snr_ours_db ?? "—", lufs: sgn(s.mean_delta_lufs, "LU") })} />
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t("compare.thresholds", { snr: r.thresholds.snr_tolerance_db ?? "—", lufs: r.thresholds.lufs_tolerance ?? "—" })}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid="cmp-result-table">
          <thead className="text-left text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
            <tr>
              <th className="px-2 py-1" />
              <th className="min-w-[11rem] px-2 py-1">{t("common.track")}</th>
              <th className="px-2 py-1">{t("common.format")}</th>
              <th className="whitespace-nowrap px-2 py-1">{t("compare.audio")}</th>
              <th className="whitespace-nowrap px-2 py-1">{t("compare.metadata")}</th>
              <th className="min-w-[14rem] px-2 py-1">{t("compare.details")}</th>
              <th className="whitespace-nowrap px-2 py-1 text-right">{t("compare.snr")}</th>
              <th className="whitespace-nowrap px-2 py-1 text-right">{t("compare.lufs")}</th>
            </tr>
          </thead>
          <tbody>
            {r.items.map((it) => {
              const expanded = open === it.ref_id;
              const detailId = `comparison-${it.ref_id}`;
              return (
                <Fragment key={it.ref_id}>
                  <tr className="cursor-pointer border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/50" onClick={() => setOpen(open === it.ref_id ? null : it.ref_id)} data-result={it.ref_id} data-verdict={it.verdict.verdict} data-audio={it.verdict.audio}>
                    <td className="px-2 py-1.5">
                      <button type="button" className="rounded p-1.5" aria-expanded={expanded}
                        aria-controls={expanded ? detailId : undefined}
                        aria-label={`${t(expanded ? "compare.collapse" : "compare.expand")} ${it.match.track?.title || it.name}`}>
                        {expanded ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
                      </button>
                    </td>
                    <td className="px-2 py-1.5">
                      <div className="font-medium">{it.match.track?.title || it.name}</div>
                      <div className="text-xs text-zinc-500 dark:text-zinc-400">{it.name}</div>
                    </td>
                    <td className="px-2 py-1.5">{it.kind.toUpperCase()}</td>
                    <td className="whitespace-nowrap px-2 py-1.5">
                      <AudioBadge kind={it.verdict.audio} />
                    </td>
                    <td className="whitespace-nowrap px-2 py-1.5">
                      <MetadataBadge kind={it.verdict.metadata} />
                    </td>
                    <td className="px-2 py-1.5 text-xs text-zinc-600 dark:text-zinc-400">{it.error ? t.msg(it.error) : [...it.verdict.audio_causes, ...it.verdict.metadata_causes].map((c) => t.msg(c)).join(" · ") || "—"}</td>
                    <td className={`whitespace-nowrap px-2 py-1.5 text-right font-mono text-xs tabular-nums ${snrTone(it.audio?.delta_snr_db) ?? ""}`}>{it.audio?.delta_snr_db !== undefined ? sgn(it.audio.delta_snr_db, "dB") : "—"}</td>
                    <td className="whitespace-nowrap px-2 py-1.5 text-right font-mono text-xs tabular-nums">{it.audio?.delta_lufs !== undefined ? sgn(it.audio.delta_lufs, "LU") : "—"}</td>
                  </tr>
                  {expanded && (
                    <tr id={detailId} className="bg-zinc-50/60 dark:bg-zinc-900/60">
                      <td colSpan={8}>
                        <CompareDetail item={it} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ page

export function ComparePage() {
  const t = useT();
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["compare-session"], queryFn: api.compareState, refetchInterval: (q) => (q.state.data?.status === "running" ? 1500 : false) });
  const s = st.data;
  const wsOpen = s?.workspace_open ?? false;
  const cfg = useQuery({ queryKey: ["app-config"], queryFn: api.appConfig, staleTime: 60_000 });
  const refRoots = (cfg.data?.reference_roots ?? []).filter((r) => !r.error);
  const hasReference = refRoots.length > 0;
  const [storedSource, setSource] = usePersistentState<RefSource | "">("flacflow.compareSource", "");
  // reference folders are the default when mounted; a stale "reference" choice falls back to the export folders
  const source: RefSource = storedSource === "upload" || storedSource === "export" ? storedSource : hasReference ? "reference" : "export";
  const tracks = useQuery({ queryKey: ["compare-tracks"], queryFn: api.compareTracks, enabled: wsOpen });
  const [profile, setProfile] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["compare-session"] });
    void qc.invalidateQueries({ queryKey: ["compare-report"] });
  };
  useEffect(() => {
    if (profile === null && s?.profiles?.length) setProfile(s.profile_id ?? s.profiles[0]?.id ?? null);
  }, [s, profile]);

  const addPaths = async (paths: string[]) => {
    setBusy(true);
    try {
      const r = await api.compareAdd(paths);
      toast(`${t("compare.filesAddedN", { n: r.added })}${r.skipped.length ? `, ${t("compare.skippedN", { n: r.skipped.length })}` : ""}`, r.skipped.length ? "error" : "info");
    } catch (e) {
      toast(errMsg(e), "error");
    } finally {
      setBusy(false);
      refresh();
    }
  };
  const upload = async (files: File[]) => {
    setBusy(true);
    let added = 0;
    for (const f of files) {
      try {
        const r = await api.compareUpload(f);
        added += r.added;
        for (const e of r.errors) toast(`${e.name}: ${t.msg(e.error)}`, "error");
      } catch (e) {
        toast(`${f.name}: ${errMsg(e)}`, "error");
      }
    }
    setBusy(false);
    if (added) toast(t("compare.filesUploadedN", { n: added }));
    refresh();
  };
  const run = useMutation({ mutationFn: () => api.compareRun(profile), onSuccess: refresh, onError: (e) => toast(errMsg(e), "error") });
  const cancel = useMutation({ mutationFn: api.compareCancel, onSuccess: refresh });
  const discard = useMutation({
    mutationFn: api.compareDiscard,
    onMutate: () => setDiscarding(true),
    onError: (e) => {
      setDiscarding(false);
      toast(errMsg(e), "error");
    },
    onSuccess: async () => {
      qc.removeQueries({ queryKey: ["compare-report"] });
      await qc.invalidateQueries({ queryKey: ["compare-session"] });
      setDiscarding(false);
      toast(t("compare.sessionDiscardedTemporary"));
    },
  });
  const acoustic = useMutation({ mutationFn: api.compareAudioMatch, onSuccess: refresh });
  const rematch = useMutation({ mutationFn: api.compareRematch, onSuccess: refresh });

  if (!s)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  const running = s.status === "running";
  const refs = s.refs;
  const included = refs.filter((r) => r.included).length;
  const p = s.progress;

  return (
    <div className="space-y-4" data-testid="compare-page">
      <PageHeader title={t("tools.titleCompare")} subtitle={t("compare.compareTheExports")} breadcrumb={[{ label: t("common.tools"), to: "/tools" }, { label: t("compare.compare") }]} />
      <p className="max-w-4xl text-sm text-zinc-600 dark:text-zinc-400">
        {t.rich("compare.intro", { key: <b>{t("compare.fidelityToTheFlacSource")}</b> })}
      </p>
      {!wsOpen ? (
        <div className="card p-4 text-sm" data-testid="cmp-no-workspace">
          {t.rich("compare.requiresWorkspace", {
            link: (
              <Link to="/" className="link underline">
                {t("compare.openAWorkspace")}
              </Link>
            ),
          })}
        </div>
      ) : (
        <>
          <Step n={1} title={t("compare.filesToCompare")}>
            <div className="space-y-3">
              <SourceCards
                value={source}
                onChange={setSource}
                items={[
                  {
                    value: "reference",
                    icon: Library,
                    title: t("compare.referenceFolders"),
                    hint: hasReference ? refRoots.map((r) => r.path).join(", ") : t(cfg.data?.local ? "local.reference" : "compare.referenceNotMounted"),
                    disabled: !hasReference,
                  },
                  { value: "export", icon: FolderOutput, title: t("compare.exportFolders"), hint: t("compare.exportFoldersHint") },
                  { value: "upload", icon: Upload, title: t("compare.uploadFiles"), hint: t("compare.uploadFilesHint") },
                ]}
              />
              {source === "upload" ? (
                <DropZone onFiles={(f) => void upload(f)} busy={busy || running} />
              ) : (
                <ExportBrowser key={source} scope={source} onAdd={(paths) => void addPaths(paths)} busy={busy || running} />
              )}
            </div>
          </Step>
          <Step n={2} title={t("compare.matchingWithThe")}>
            {refs.length === 0 ? (
              <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("compare.noReferencesAdded")}</p>
            ) : (
              <div className="space-y-2">
                <MatchTable refs={refs} tracks={tracks.data ?? []} disabled={running} onChange={refresh} />
                <Button disabled={running} onClick={() => rematch.mutate()}>
                  {t("compare.recomputeMatches")}
                </Button>{" "}
                <Button disabled={running || acoustic.isPending || refs.every((r) => r.manual)} onClick={() => acoustic.mutate()}>
                  {t("compare.audioMatch")}
                </Button>
                <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("compare.audioHelp")}</p>
                {acoustic.error && <Alert tone="error">{errMsg(acoustic.error)}</Alert>}
              </div>
            )}
          </Step>
          <Step n={3} title={t("compare.profileAndComparison")}>
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-sm">
                {t("common.exportProfile")}
                <select className="select !w-auto" value={profile ?? ""} onChange={(e) => setProfile(Number(e.target.value))} disabled={running} data-testid="cmp-profile">
                  {(s.profiles ?? []).map((pr) => (
                    <option key={pr.id} value={pr.id}>
                      {pr.name}
                    </option>
                  ))}
                </select>
              </label>
              <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("compare.forMp3References")}</span>
              {running ? (
                <Button variant="danger-ghost" icon={Square} onClick={() => cancel.mutate()} data-testid="cmp-cancel">
                  {t("compare.stopComparison")}
                </Button>
              ) : (
                <Button variant="primary" disabled={included === 0 || profile === null} onClick={() => run.mutate()} data-testid="cmp-run">
                  {t("compare.compareNPairs", { n: included })}
                </Button>
              )}
            </div>
            {running && p && (
              <Progress
                className="mt-3"
                testId="cmp-progress"
                done={p.done}
                total={p.total}
                label={`${p.stage ? t.msg(p.stage) : t("compare.compare")}${p.current ? ` · ${p.current}` : ""}`}
                detail={`${p.done}/${p.total}`}
              />
            )}
            {s.status === "error" && <Alert tone="error" className="mt-2">{t.msg(s.message)}</Alert>}
            {s.status === "cancelled" && <Alert tone="warn" className="mt-2">{t("compare.comparisonStopped")}</Alert>}
          </Step>
          {s.has_results && !discarding && (
            <Step n={4} title={t("compare.results")}>
              <div className="mb-3 flex flex-wrap gap-2">
                <a className="btn" href={api.compareReportDownloadUrl} download data-testid="cmp-download">
                  <Download size={16} aria-hidden /> {t("compare.downloadJsonReport")}
                </a>
                <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDiscard(true)} data-testid="cmp-discard">
                  {t("compare.discardSession")}
                </Button>
              </div>
              <Results />
            </Step>
          )}
          {!s.has_results && s.exists && refs.length > 0 && (
            <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDiscard(true)} data-testid="cmp-discard">
              {t("compare.discardSession")}
            </Button>
          )}
        </>
      )}
      <ConfirmDialog
        open={confirmDiscard}
        title={t("compare.discardTheComparison")}
        message={t("compare.uploadedFilesAnd")}
        confirmLabel={t("compare.discardSession")}
        danger
        onConfirm={() => {
          setConfirmDiscard(false);
          discard.mutate();
        }}
        onCancel={() => setConfirmDiscard(false)}
      />
    </div>
  );
}

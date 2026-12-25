import { useQuery } from "@tanstack/react-query";
import { Check, Eraser, Wand2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { type Assignment, BUILDER_FIELDS, GROUP_NAME, assign, buildRegex, sl, tokenAt } from "../patternBuilder";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { labelMap, useT } from "../i18n";

const SOURCE_LABEL = labelMap("patternSource");

// one hue per group (never the only cue: every group also carries its name above it)
const HUES = [
  "bg-indigo-100 text-indigo-900 dark:bg-indigo-900/50 dark:text-indigo-100",
  "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-100",
  "bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100",
  "bg-sky-100 text-sky-900 dark:bg-sky-900/50 dark:text-sky-100",
  "bg-rose-100 text-rose-900 dark:bg-rose-900/50 dark:text-rose-100",
  "bg-violet-100 text-violet-900 dark:bg-violet-900/50 dark:text-violet-100",
];

interface Props {
  open: boolean;
  onClose: () => void;
  /** the rule's `source` param: filename | folder | path */
  source: string;
  onUse: (regex: string) => void;
}

/** «Costruisci dal nome file»: select parts of a sample string, assign them to tags, get a regex (DESIGN 13.5). */
export function PatternBuilder({ open, onClose, source, onUse }: Props) {
  const t = useT();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, retry: false, enabled: open && wsLoaded });
  const [albumPick, setAlbumPick] = useState<number | null>(null);
  const albumId = albumPick ?? albums.data?.[0]?.id ?? null;
  const [sampleIdx, setSampleIdx] = useState(0);
  const [scope, setScope] = useState<"album" | "workspace">("album");
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [generalize, setGeneralize] = useState(false);
  const [anchor, setAnchor] = useState<number | null>(null);
  const [focus, setFocus] = useState(0);
  const [custom, setCustom] = useState("");
  const dragging = useRef(false);

  // the sample strings: the exact text the rule would see, for every track of the album
  const samples = useQuery({
    queryKey: ["regex-samples", albumId, source],
    queryFn: () => api.testRegex({ pattern: "", source, album_id: albumId ?? undefined }),
    enabled: open && albumId !== null,
  });
  const list = samples.data?.items ?? [];
  const sample = list[sampleIdx]?.text ?? "";
  const chars = useMemo(() => Array.from(sample), [sample]);

  useEffect(() => {
    if (!open) return;
    setAssignments([]);
    setAnchor(null);
    setFocus(0);
  }, [open, sample]);
  useEffect(() => {
    const up = () => (dragging.current = false);
    window.addEventListener("mouseup", up);
    return () => window.removeEventListener("mouseup", up);
  }, []);

  const built = useMemo(() => buildRegex(sample, assignments, generalize), [sample, assignments, generalize]);
  const regex = assignments.length > 0 ? built.regex : "";
  const preview = useQuery({
    queryKey: ["regex-preview", regex, source, scope, albumId],
    queryFn: () => api.testRegex({ pattern: regex, source, album_id: scope === "album" ? (albumId ?? undefined) : undefined }),
    enabled: open && regex !== "" && (scope === "workspace" || albumId !== null),
    placeholderData: (prev) => prev,
  });

  const sel = anchor === null ? null : ([Math.min(anchor, focus), Math.max(anchor, focus) + 1] as const);
  const selText = sel ? sl(sample, sel[0], sel[1]) : "";

  const doAssign = (field: string) => {
    if (!sel) return;
    setAssignments((l) => assign(l, { start: sel[0], end: sel[1], field }));
  };
  const customOk = GROUP_NAME.test(custom);
  const move = (e: React.KeyboardEvent) => {
    const last = chars.length - 1;
    let f = focus;
    if (e.key === "ArrowRight") f = Math.min(last, focus + 1);
    else if (e.key === "ArrowLeft") f = Math.max(0, focus - 1);
    else if (e.key === "Home") f = 0;
    else if (e.key === "End") f = last;
    else if (e.key === "Escape" && anchor !== null) {
      e.stopPropagation();
      e.preventDefault();
      setAnchor(null);
      return;
    } else return;
    e.preventDefault();
    if (!e.shiftKey || anchor === null) setAnchor(e.shiftKey ? focus : f);
    setFocus(f);
  };

  // grouped rendering: [assignment index | -1, from, to]
  const runs = useMemo(() => {
    const out: { g: number; from: number; to: number }[] = [];
    for (let i = 0; i < chars.length; i++) {
      const g = assignments.findIndex((a) => i >= a.start && i < a.end);
      const prev = out[out.length - 1];
      if (prev && prev.g === g) prev.to = i + 1;
      else out.push({ g, from: i, to: i + 1 });
    }
    return out;
  }, [chars, assignments]);

  const noWs = albums.isError;
  const pv = preview.data;
  const shownGroups = useMemo(() => assignments.map((a) => a.field), [assignments]);

  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onClose}
      size="lg"
      title={t("export.buildTheRegex")}
      subtitle={t("export.patternSubtitle", { source: SOURCE_LABEL[source] ?? source })}
      testId="pattern-builder"
      footer={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" icon={Check} disabled={!regex || pv?.ok === false} onClick={() => onUse(regex)}>
            {t("export.useThisRegex")}
          </Button>
        </>
      }
    >
      {noWs ? (
        <Alert tone="info">{t("export.openAWorkspace")}</Alert>
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-3">
            <Field label={t("common.album")}>
              <select className="select w-auto max-w-xs" value={albumId ?? ""} onChange={(e) => (setAlbumPick(Number(e.target.value)), setSampleIdx(0))}>
                {(albums.data ?? []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name ?? a.folder_name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={t("export.sample")} className="min-w-0 flex-1">
              <select className="select" value={sampleIdx} onChange={(e) => setSampleIdx(Number(e.target.value))} data-testid="pb-sample">
                {list.map((it, i) => (
                  <option key={it.track_id} value={i}>
                    {it.text}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          <div>
            <div className="mb-1 text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("export.sampleSelectA")}</div>
            <div
              role="group"
              tabIndex={0}
              aria-label={t("export.sampleTextAria", { sample })}
              className="flex flex-wrap items-end gap-y-1 rounded-control border border-zinc-300 bg-white px-2 py-2 font-mono text-base select-none focus-visible:outline-2 focus-visible:outline-indigo-600 dark:border-zinc-700 dark:bg-zinc-950"
              onKeyDown={move}
              data-testid="pb-sample-text"
            >
              {runs.map((r) => {
                const a = r.g >= 0 ? assignments[r.g] : null;
                return (
                  <span key={`${r.from}`} className="inline-flex flex-col items-start">
                    <span className="h-3.5 px-0.5 text-[10px] leading-3.5 font-sans font-semibold text-zinc-600 dark:text-zinc-300">{a ? a.field : ""}</span>
                    <span className={`inline-flex rounded-chip ${a ? HUES[r.g % HUES.length] : ""}`}>
                      {chars.slice(r.from, r.to).map((c, k) => {
                        const i = r.from + k;
                        const on = sel !== null && i >= sel[0] && i < sel[1];
                        return (
                          <span
                            key={i}
                            data-i={i}
                            aria-hidden
                            className={`inline-block min-w-[0.6em] cursor-text text-center ${on ? "bg-indigo-600 text-(--on-accent)" : ""} ${a ? "" : "text-zinc-800 dark:text-zinc-200"}`}
                            onMouseDown={(e) => {
                              if (e.detail > 1) return;
                              dragging.current = true;
                              setAnchor(i);
                              setFocus(i);
                            }}
                            onMouseEnter={() => dragging.current && setFocus(i)}
                            onDoubleClick={() => {
                              const [x, y] = tokenAt(sample, i);
                              setAnchor(x);
                              setFocus(y - 1);
                            }}
                          >
                            {c === " " ? " " : c}
                          </span>
                        );
                      })}
                    </span>
                  </span>
                );
              })}
              {chars.length === 0 && <span className="text-sm text-zinc-500">{samples.isLoading ? t("common.loading") : t("export.noSampleAvailable")}</span>}
            </div>
            <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400" aria-live="polite">
              {sel ? (
                <>
                  {t.rich("export.selectionInfo", { text: <span className="font-mono text-zinc-800 dark:text-zinc-200">«{selText}»</span>, from: sel[0] + 1, to: sel[1] })}
                </>
              ) : (
                t("export.dragWithThe")
              )}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("export.assignTheSelection")}>
            <span className="text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("export.assignTo")}</span>
            {BUILDER_FIELDS.map((f) => (
              <Button key={f.id} size="sm" disabled={!sel} onClick={() => doAssign(f.id)} data-testid={`pb-assign-${f.id}`}>
                {t(f.label)}
              </Button>
            ))}
            <input
              className="input input-sm w-32 font-mono"
              placeholder={t("export.otherTag")}
              aria-label={t("export.nameOfAnother")}
              value={custom}
              onChange={(e) => setCustom(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && customOk && sel && (doAssign(custom), setCustom(""))}
            />
            <Button size="sm" disabled={!sel || !customOk} onClick={() => (doAssign(custom), setCustom(""))}>
              {t("export.assign")}
            </Button>
            <Button size="sm" icon={X} disabled={!sel || !assignments.some((a) => sel && a.start < sel[1] && a.end > sel[0])} onClick={() => sel && setAssignments((l) => l.filter((a) => !(a.start < sel[1] && a.end > sel[0])))}>
              {t("export.unassign")}
            </Button>
            <Button size="sm" icon={Eraser} disabled={assignments.length === 0} onClick={() => setAssignments([])}>
              {t("export.reset")}
            </Button>
          </div>

          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={generalize} onChange={(e) => setGeneralize(e.target.checked)} data-testid="pb-generalize" />
            <span>
              {t("export.generaliseSeparators")}
              <span className="block text-xs text-zinc-500 dark:text-zinc-400">
                {t.rich("export.generaliseHelp", { ws: <code>\s+</code>, dash: <code>[-–—]</code> })}
              </span>
            </span>
          </label>

          <div>
            <div className="mb-0.5 text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("export.generatedRegex")}</div>
            <code className="block overflow-x-auto rounded-control bg-zinc-100 px-2 py-1.5 font-mono text-sm break-all whitespace-pre-wrap dark:bg-zinc-800" data-testid="pb-regex">
              {regex || t("export.assignAtLeast")}
            </code>
            {built.notes.length > 0 && regex && (
              <Alert tone="warn" className="mt-2">
                {built.notes.join(". ")}.
              </Alert>
            )}
          </div>

          {regex && (
            <div data-testid="pb-preview" aria-busy={preview.isFetching} className={preview.isFetching ? "opacity-60" : ""}>
              <div className="mb-1 flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("common.preview")}</span>
                <select className="select input-sm w-auto" value={scope} onChange={(e) => setScope(e.target.value as "album" | "workspace")} aria-label={t("export.previewScope")}>
                  <option value="album">{t("export.thisAlbum")}</option>
                  <option value="workspace">{t("export.wholeWorkspace")}</option>
                </select>
                {pv?.ok && (
                  <Badge tone={pv.matched === pv.total ? "ok" : "warn"} data-testid="pb-count">
                    {pv.matched === pv.total ? <Check size={12} aria-hidden /> : <X size={12} aria-hidden />}
                    {t("export.matchedOfTotal", { matched: pv.matched, n: pv.total })}
                  </Badge>
                )}
              </div>
              {pv?.ok === false ? (
                <Alert tone="error">{t("settings.invalidRegex", { err: pv.error ?? "" })}</Alert>
              ) : (
                pv && (
                  <div className="max-h-64 overflow-auto rounded-control border border-zinc-200 dark:border-zinc-700">
                    <table className="w-full text-left text-xs">
                      <thead className="sticky top-0 bg-zinc-50 dark:bg-zinc-800">
                        <tr>
                          <th className="px-2 py-1 font-medium">{t("common.file")}</th>
                          {shownGroups.map((g) => (
                            <th key={g} className="px-2 py-1 font-medium">
                              {g}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {pv.items.map((it) => (
                          <tr key={it.track_id} className={it.groups ? "" : "bg-amber-50 dark:bg-amber-950/30"} data-match={it.groups ? "yes" : "no"}>
                            <td className="px-2 py-1 font-mono">
                              {it.groups ? null : <X size={12} aria-hidden className="mr-1 inline text-amber-700 dark:text-amber-400" />}
                              {it.text}
                              {!it.groups && <span className="ml-2 font-sans text-amber-800 dark:text-amber-300">{t("export.noMatch")}</span>}
                            </td>
                            {shownGroups.map((g) => (
                              <td key={g} className="px-2 py-1 font-mono">
                                {it.groups?.[g] ?? ""}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )
              )}
            </div>
          )}
          <p className="flex items-center gap-1 text-xs text-zinc-500 dark:text-zinc-400">
            <Wand2 size={12} aria-hidden />
            {t("export.theRegexIs")}
          </p>
        </>
      )}
    </Dialog>
  );
}

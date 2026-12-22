import { Download, FileUp } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import {
  EqFileError, eqPresetNameKey, formatEqJson, formatEqText, parseEqJson, parseEqText, responseCurve,
  MAX_EQ_PRESETS, WEB_AUDIO_SHELF_Q, type SavedPreset,
} from "../audio/eqFiles";
import type { EqSettings } from "../audio/equalizer";
import { useEqPresets } from "../hooks/useEqPresets";
import { useT, fmtNumber } from "../i18n";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";

interface Editor {
  current: SavedPreset;
  load: (p: SavedPreset) => void;
  monitor?: (s: EqSettings | null) => void;
  sampleRate?: number | null;
}

function download(name: string, text: string, json: boolean) {
  const blob = new Blob([text], { type: json ? "application/json" : "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.download = name.replace(/[^\p{L}\p{N}_. -]/gu, "_") + (json ? ".json" : ".txt");
  a.href = URL.createObjectURL(blob);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

function EqCurve({ preset, rate, warn }: { preset: SavedPreset; rate: number; warn: boolean }) {
  const t = useT();
  const data = useMemo(() => {
    const maxHz = Math.min(20_000, rate * 0.499);
    const frequencies = Array.from({ length: 1025 }, (_, i) => 20 * (maxHz / 20) ** (i / 1024));
    const requested = responseCurve(preset, rate, frequencies, true);
    const actual = responseCurve(preset, rate, frequencies, false);
    const limit = Math.max(6, Math.ceil(Math.max(...[...requested, ...actual].map(Math.abs)) / 3) * 3);
    const delta = requested.map((v, i) => Math.abs(v - actual[i]!));
    const max = Math.max(...delta);
    const path = (curve: number[]) => curve.map((v, i) => `${40 + i * 0.625},${92 - v * 78 / limit}`).join(" ");
    return { requested: path(requested), actual: path(actual), limit, max, maxHz, hz: frequencies[delta.indexOf(max)]! };
  }, [preset, rate]);
  const title = t("eqFile.chart", { rate: fmtNumber(rate) });
  return <figure className="space-y-2">
    <figcaption className="flex flex-wrap gap-3 text-xs">
      <span>{title}</span>
      <span className="text-indigo-600 dark:text-indigo-300">{t("eqFile.actual")}</span>
      {warn && <span className="text-amber-700 dark:text-amber-400">{t("eqFile.requested")}</span>}
    </figcaption>
    <svg viewBox="0 0 720 210" role="img" aria-label={title} className="w-full rounded-md bg-zinc-50 dark:bg-zinc-950">
      {[-1, 0, 1].map((n) => <g key={n}>
        <line x1="40" x2="680" y1={92 - 78*n} y2={92 - 78*n} stroke="currentColor" opacity={0.2} />
        <text x="34" y={96 - 78*n} fill="currentColor" fontSize="12" textAnchor="end">{n * data.limit}</text>
      </g>)}
      {[20, 100, 1000, 10000, 20000].filter((f) => f <= data.maxHz).map((f) => {
        const x = 40 + 640 * Math.log(f/20) / Math.log(data.maxHz/20);
        return <g key={f}><line x1={x} x2={x} y1="14" y2="170" stroke="currentColor" opacity={0.12} />
          <text x={x} y="193" textAnchor="middle" fill="currentColor" fontSize="12">{fmtNumber(f)} Hz</text></g>;
      })}
      <polyline points={data.actual} stroke="currentColor" fill="none" strokeWidth="2.5" className="text-indigo-600 dark:text-indigo-300" />
      {warn && <polyline points={data.requested} stroke="currentColor" fill="none" strokeWidth="2" strokeDasharray="5 4" className="text-amber-700 dark:text-amber-400" />}
    </svg>
    {warn && <Alert tone="warn">{t("eqFile.shelf", { db: fmtNumber(data.max, 3), hz: fmtNumber(data.hz, 1) })}</Alert>}
  </figure>;
}

export function EqFiles({ editor }: { editor?: Editor }) {
  const t = useT();
  const store = useEqPresets();
  const file = useRef<HTMLInputElement>(null);
  const [exporting, setExporting] = useState(false);
  const [incoming, setIncoming] = useState<SavedPreset[]>([]);
  const [index, setIndex] = useState(0);
  const [replace, setReplace] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [monitoring, setMonitoring] = useState(false);
  const [warning, setWarning] = useState(false);
  const [error, setError] = useState("");
  const rate = editor?.sampleRate ?? 48000;
  const showError = (err: unknown) => setError(err instanceof EqFileError
    ? [err.line ? t("eqFile.line", { n: err.line }) : "", t(`eqFile.${err.issue}`), err.parameter, String(err.value ?? "").slice(0, 80),
      err.min != null && err.max != null ? `${err.min}–${err.max}` : ""].filter(Boolean).join(" · ")
    : t("eqFile.read"));
  const saveFile = (name: string, json: boolean, content: () => string) => {
    try { download(name, content(), json); setError(""); setExporting(false); }
    catch (err) { showError(err); }
  };
  const read = async (f: File) => {
    setError("");
    if (f.size > 1024 * 1024 || !/\.(txt|json)$/i.test(f.name)) { setError(t("eqFile.badFile")); return; }
    try {
      const text = await f.text();
      const parsed = /\.txt$/i.test(f.name) ? parseEqText(text, f.name.slice(0, -4), rate) : null;
      const list = parsed ? [parsed.preset] : parseEqJson(text);
      setIndex(0);
      setWarning(!!parsed?.shelfDeviations.length);
      setIncoming(list);
      setReplace(false);
      setAccepted(false);
    } catch (err) { showError(err); }
  };
  const pick = incoming[index];
  const conflicts = new Set(store.presets.map((p) => eqPresetNameKey(p.name)));
  const existing = incoming.filter((p) => conflicts.has(eqPresetNameKey(p.name)));
  const additions = incoming.filter((p) => replace || !conflicts.has(eqPresetNameKey(p.name)));
  const keys = new Set(additions.map((p) => eqPresetNameKey(p.name)));
  const merged = [...store.presets.filter((p) => !keys.has(eqPresetNameKey(p.name))), ...additions];
  const close = () => {
    if (monitoring) editor?.monitor?.(null);
    setMonitoring(false);
    setIncoming([]);
  };
  const effective = (p: SavedPreset) => warning ? { ...p, bands: p.bands.map((b) =>
    b.type === "peaking" ? b : { ...b, q: WEB_AUDIO_SHELF_Q }) } : p;
  const allowed = !warning || accepted;
  return <div className="space-y-2">
    <div className="flex flex-wrap gap-2">
      <input type="file" accept=".json,.txt" ref={file} hidden data-testid="eq-file"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void read(f); }} />
      <Button size="sm" icon={FileUp} onClick={() => file.current?.click()}>{t("eqFile.import")}</Button>
      {editor && <Button size="sm" icon={Download} onClick={() => { setError(""); setExporting(true); }}>{t("eqFile.export")}</Button>}
      {!editor && store.presets.length > 0 && <Button size="sm" icon={Download} onClick={() =>
        saveFile("flacflow-eq", true, () => formatEqJson(store.presets, "collection"))}>{t("eqFile.all")}</Button>}
    </div>
    {error && !exporting && <Alert tone="error">{error}</Alert>}
    {exporting && editor && <Dialog open title={t("eqFile.export")} subtitle={editor.current.name}
      onClose={() => { setError(""); setExporting(false); }}
      footer={<Button onClick={() => { setError(""); setExporting(false); }}>{t("common.cancel")}</Button>}>
      <p className="text-sm">{t("eqFile.what")}</p>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => saveFile(editor.current.name, true, () => formatEqJson([editor.current], "preset"))}>{t("eqFile.json")}</Button>
        <Button onClick={() => saveFile(editor.current.name, false, () => formatEqText(editor.current, rate))}>{t("eqFile.text")}</Button>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
    </Dialog>}
    {pick && <Dialog enterPrimary open size="lg" testId="eq-import" title={t("eqFile.preview")} busy={store.pending} onClose={close}
      footer={<>
        <Button disabled={store.pending} onClick={close}>{t("common.cancel")}</Button>
        {editor && <Button disabled={!allowed || store.pending} onClick={() => { close(); editor.load(effective(pick)); }}>{t("eqFile.load")}</Button>}
        <Button variant="primary" disabled={!allowed || store.busy || !additions.length || merged.length > MAX_EQ_PRESETS}
          onClick={() => store.save(merged.map((p) => keys.has(eqPresetNameKey(p.name)) ? effective(p) : p),
            { onSuccess: () => { close(); toast(t("eqFile.saved", { n: additions.length })); } })}>
          {t("eqFile.apply", { n: additions.length })}
        </Button>
      </>}>
      <Field label={t("eqFile.count", { n: incoming.length })}>
        <select value={index} className="select w-full" onChange={(e) => {
          if (monitoring) editor?.monitor?.(null);
          setMonitoring(false); setIndex(Number(e.target.value));
        }}>{incoming.map((p, i) => <option value={i} key={p.name}>{p.name}</option>)}</select>
      </Field>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        {t("eqStore.summary", { n: pick.bands.length, db: pick.preampDb })}
        {editor?.monitor && <Button size="sm" aria-pressed={monitoring} onClick={() => {
          editor.monitor?.(monitoring ? null : { bands: effective(pick).bands, preampDb: pick.preampDb, enabled: true });
          setMonitoring(!monitoring);
        }}>{t(monitoring ? "eqFile.restore" : "eqFile.audition")}</Button>}
      </div>
      <EqCurve preset={pick} rate={rate} warn={warning} />
      {warning && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={accepted}
        onChange={(e) => setAccepted(e.target.checked)} />{t("eqFile.accept")}</label>}
      {existing.length > 0 && <div className="space-y-2 text-sm">
        <p className="break-all">{t("eqFile.conflicts", { names: existing.map((p) => p.name).join(", ") })}</p>
        <select className="select" aria-label={t("eqFile.conflicts", { names: existing.map((p) => p.name).join(", ") })}
          value={replace ? "replace" : "keep"} onChange={(e) => setReplace(e.target.value === "replace")}>
          <option value="keep">{t("eqFile.keep")}</option><option value="replace">{t("eqFile.replace")}</option>
        </select>
      </div>}
      {merged.length > MAX_EQ_PRESETS && <Alert tone="error">{t("eqFile.too-many-presets")}</Alert>}
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("eqStore.shared")}</p>
      {store.error && <Alert tone="error">{store.error.message}</Alert>}
    </Dialog>}
  </div>;
}

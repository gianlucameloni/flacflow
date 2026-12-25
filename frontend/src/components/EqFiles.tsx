import { Download, Ellipsis, FileUp } from "lucide-react";
import { AudioComparison } from "./AudioComparison";
import { playItemAudioUrl, usePlayer } from "./Player";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import {
  EqFileError, eqPresetNameKey, formatEqJson, formatEqText, parseEqJson, parseEqText, responseCurve,
  MAX_EQ_PRESETS, MAX_EQ_PRESET_NAME, suggestPresetName, WEB_AUDIO_SHELF_Q, type SavedPreset,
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
    <svg viewBox="0 0 720 210" role="img" aria-label={title} className="w-full rounded-control bg-zinc-50 dark:bg-zinc-950">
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

export function EqFiles({ editor, create }: { editor?: Editor; create?: ReactNode }) {
  const t = useT();
  const store = useEqPresets();
  const player = usePlayer();
  const [entry, setEntry] = useState<number | null>(null);
  const [blind, setBlind] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const comparing = entry !== null && entry === player.queue.active && !!player.current;
  const back = () => {
    setEntry(null);
    requestAnimationFrame(() => trigger.current?.focus());
  };
  useEffect(() => {
    if (entry !== null && !comparing) back();
  }, [entry, comparing]);
  const file = useRef<HTMLInputElement>(null);
  const [textName, setTextName] = useState<string | null>(null);
  const [revision, setRevision] = useState<string>();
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
  const saveCollection = () => {
    try { download("flacflow-eq", formatEqJson(store.presets, "collection"), true); setError(""); }
    catch (err) { showError(err); }
  };
  const read = async (f: File) => {
    setError("");
    if (f.size > 1024 * 1024 || !/\.(txt|peq|json)$/i.test(f.name)) { setError(t("eqFile.badFile")); return; }
    try {
      const text = await f.text();
      const base = f.name.slice(0, -4).trim() || t("player.eqPreset");
      const parsed = /\.(txt|peq)$/i.test(f.name) ? parseEqText(text, suggestPresetName(base, []), rate) : null;
      setRevision(store.revision);
      setTextName(parsed ? suggestPresetName(base, store.presets) : null);
      const list = parsed ? [parsed.preset] : parseEqJson(text);
      setIndex(0);
      setWarning(!!parsed?.shelfDeviations.length);
      setIncoming(list);
      setReplace(false);
      setAccepted(false);
    } catch (err) { showError(err); }
  };
  const stale = revision !== store.revision;
  const source = incoming[index];
  const pick = source && textName !== null ? { ...source, name: textName.trim() } : source;
  const candidates = textName !== null && pick ? [pick] : incoming;
  const conflicts = new Set(store.presets.map((p) => eqPresetNameKey(p.name)));
  const existing = candidates.filter((p) => conflicts.has(eqPresetNameKey(p.name)));
  const additions = candidates.filter((p) => replace || !conflicts.has(eqPresetNameKey(p.name)));
  const keys = new Set(additions.map((p) => eqPresetNameKey(p.name)));
  const merged = [...store.presets.filter((p) => !keys.has(eqPresetNameKey(p.name))), ...additions];
  const close = () => {
    if (monitoring) editor?.monitor?.(null);
    setMonitoring(false);
    setIncoming([]);
  };
  const effective = (p: SavedPreset) => warning ? { ...p, bands: p.bands.map((b) =>
    b.type === "peaking" ? b : { ...b, q: WEB_AUDIO_SHELF_Q }) } : p;
  const allowed = (!warning || accepted) && !!pick?.name && [...pick.name].length <= MAX_EQ_PRESET_NAME;
  const originalConflict = textName !== null && source && conflicts.has(eqPresetNameKey(source.name));
  return <div className="space-y-2">
    <div className="flex flex-wrap gap-2">
      {!store.busy && <input type="file" accept=".json,.txt,.peq" ref={file} hidden data-testid="eq-file"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void read(f); }} />}
      {create}
      <Button size={create ? "md" : "sm"} disabled={store.busy} icon={FileUp} onClick={() => file.current?.click()}>{t("eqFile.import")}</Button>
      {!editor && store.presets.length > 0 && <Button size={create ? "md" : "sm"} icon={Download} onClick={saveCollection}>{t("eqFile.all")}</Button>}
    </div>
    {error && <Alert tone="error">{error}</Alert>}
    {pick && <Dialog enterPrimary={!comparing} open size="lg" testId="eq-import"
      title={t(comparing ? "comparison.eq" : "eqFile.preview")} busy={store.pending || blind} onClose={comparing ? back : close}
      footer={comparing ? !blind && <Button onClick={back}>{t("eqFile.back")}</Button> : <>
        <Button disabled={store.pending} onClick={close}>{t("common.cancel")}</Button>
        {editor && <Button disabled={!allowed || store.pending} onClick={() => { close(); editor.load(effective(pick)); }}>{t("eqFile.load")}</Button>}
        <Button variant="primary" disabled={stale || !allowed || store.busy || !additions.length || merged.length > MAX_EQ_PRESETS}
          onClick={() => store.save(merged.map((p) => keys.has(eqPresetNameKey(p.name)) ? effective(p) : p),
            { onSuccess: () => { close(); toast(t("eqFile.saved", { n: additions.length })); } })}>
          {t("eqFile.apply", { n: additions.length })}
        </Button>
      </>}>
      {comparing && player.current ? <AudioComparison embedded url={playItemAudioUrl(player.current)}
        title={player.current.title} duration={player.current.duration} channels={player.current.channels ?? 0}
        initialStart={player.now()} source={{ eq: { ...effective(pick), enabled: true } }}
        profileName={pick.name} onBlindChange={setBlind} onClose={back} /> : <>
      {textName !== null ? <>
        <Field label={t("player.eqPresetName")} error={[...pick.name].length > MAX_EQ_PRESET_NAME ? t("eqStore.length") : undefined}>
          <input className="input w-full" value={textName} onChange={e => { setTextName(e.target.value); setReplace(false); }} />
        </Field>
        {originalConflict && !existing.length && <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="break-all">{t("eqFile.conflicts", { names: source.name })}</span>
          <Button size="sm" variant="danger-ghost" onClick={() => { setTextName(source.name); setReplace(true); }}>{t("eqFile.replace")}</Button>
        </div>}
      </> : <Field label={t("eqFile.count", { n: incoming.length })}>
        <select value={index} className="select w-full" onChange={(e) => {
          if (monitoring) editor?.monitor?.(null);
          setMonitoring(false); setIndex(Number(e.target.value));
        }}>{incoming.map((p, i) => <option value={i} key={p.name}>{p.name}</option>)}</select>
      </Field>}
      {stale && <Alert tone="error">{t("eqStore.stale")}</Alert>}
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        {t("eqStore.summary", { n: pick.bands.length, db: pick.preampDb })}
        {editor?.monitor && <Button size="sm" aria-pressed={monitoring} onClick={() => {
          editor.monitor?.(monitoring ? null : { bands: effective(pick).bands, preampDb: pick.preampDb, enabled: true });
          setMonitoring(!monitoring);
        }}>{t(monitoring ? "eqFile.restore" : "eqFile.audition")}</Button>}
        {editor?.monitor && player.current && !player.current.previewKey && <Button ref={trigger} size="sm" disabled={!allowed} onClick={() => {
          trigger.current?.closest("[data-dialog-body]")?.scrollTo(0, 0);
          setEntry(player.queue.active);
        }}>{t("comparison.eq")}</Button>}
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
      </>}
    </Dialog>}
  </div>;
}

type Action = "menu" | "rename" | "duplicate" | "delete" | "export";

export function EqPresetActions({ store, current, saved, sampleRate, onSelect }: {
  store: ReturnType<typeof useEqPresets>;
  current: SavedPreset;
  saved?: SavedPreset;
  sampleRate?: number | null;
  onSelect?: (preset: SavedPreset | undefined, revision: string) => void;
}) {
  const t = useT();
  const [action, setAction] = useState<Action>();
  const [revision, setRevision] = useState<string>();
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const stale = revision !== store.revision;
  const close = () => setAction(undefined);
  const title = {
    menu: t("eqStore.actions"), rename: t("eqStore.rename"), duplicate: t("common.duplicate"),
    delete: t("player.eqDeletePreset"), export: t("eqFile.export"),
  };
  const duplicate = action === "duplicate";
  const conflict = store.presets.some(p => (duplicate || p !== saved) && eqPresetNameKey(p.name) === eqPresetNameKey(name));
  const full = duplicate && store.presets.length >= MAX_EQ_PRESETS;
  const invalid = conflict ? t("eqFile.duplicate-name") : [...name.trim()].length > MAX_EQ_PRESET_NAME
    ? t("eqStore.length") : full ? t("eqFile.too-many-presets") : undefined;
  const save = () => {
    if (stale || (!duplicate && !saved)) return;
    const preset = { ...(duplicate ? current : saved!), name: name.trim() };
    const next = action === "delete" ? undefined : preset;
    const presets = duplicate ? [...store.presets, preset] : next
      ? store.presets.map(p => p === saved ? next : p)
      : store.presets.filter(p => p !== saved);
    store.save(presets, { onSuccess: data => { close(); onSelect?.(next, data.revision); } });
  };
  const exportFile = (json: boolean) => {
    try {
      download(current.name, json ? formatEqJson([current], "preset") : formatEqText(current, sampleRate ?? 48000), json);
      close();
    } catch (err) {
      setError(err instanceof EqFileError ? t(`eqFile.${err.issue}`) : t("eqFile.read"));
    }
  };
  return <>
    <Button icon={Ellipsis} iconOnly label={title.menu} aria-haspopup="dialog" disabled={store.pending}
      onClick={() => { setError(""); setRevision(store.revision); setAction("menu"); }} />
    {action && <Dialog key={action} open size="sm" title={title[action]} testId="eq-actions"
      subtitle={<span className="break-all">{current.name}</span>} onClose={close} busy={store.pending}
      destructive={action === "delete"} enterPrimary={duplicate || action === "rename"}
      footer={<>
        <Button disabled={store.pending} onClick={close}>{t("common.cancel")}</Button>
        {action === "delete" && <Button variant="danger" disabled={store.busy || stale || !saved} onClick={save}>{title.delete}</Button>}
        {(duplicate || action === "rename") && <Button variant="primary"
          disabled={store.busy || stale || !name.trim() || !!invalid || (!duplicate && (!saved || saved.name === name.trim()))}
          onClick={save}>{title[action]}</Button>}
      </>}>
      {action === "menu" && <div className="grid gap-2">
        {saved && <Button onClick={() => { setName(saved.name); setAction("rename"); }}>{title.rename}</Button>}
        <Button onClick={() => { setName(suggestPresetName(current.name, store.presets)); setAction("duplicate"); }}>{title.duplicate}</Button>
        <Button icon={Download} onClick={() => setAction("export")}>{title.export}</Button>
        {saved && <Button variant="danger-ghost" onClick={() => setAction("delete")}>{title.delete}</Button>}
      </div>}
      {action === "export" && <>
        <p className="text-sm">{t("eqFile.what")}</p>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => exportFile(true)}>{t("eqFile.json")}</Button>
          <Button onClick={() => exportFile(false)}>{t("eqFile.text")}</Button>
        </div>
      </>}
      {(duplicate || action === "rename") && <Field label={t("player.eqPresetName")} error={invalid}>
        <input className="input w-full" value={name} onChange={event => setName(event.target.value)} />
      </Field>}
      {action === "delete" && <p>{t("eqStore.confirmDelete")}</p>}
      {stale && <Alert tone="error">{t("eqStore.stale")}</Alert>}
      {(error || store.error) && <Alert tone="error">{error || store.error?.message}</Alert>}
    </Dialog>}
  </>;
}

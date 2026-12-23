import { EqCurve } from "./EqCurve";
import { EqFiles, EqPresetActions } from "./EqFiles";
import { Plus, X } from "lucide-react";
import { useState, useRef, useEffect } from "react";
import {
  DEFAULT_BAND, EQ_LIMITS, FILTER_TYPES, MAX_EQ_BANDS, limitEq, type EqBand, type EqSettings,
} from "../audio/equalizer";
import { MAX_EQ_PRESET_NAME, MAX_EQ_PRESETS, type SavedPreset } from "../audio/eqFiles";
import { BrowserPresets } from "./BrowserPresets";
import { presetKey, useEqPresets } from "../hooks/useEqPresets";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { useT } from "../i18n";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";

type Preset = Pick<EqSettings, "bands" | "preampDb">;

const band = (type: EqBand["type"], frequency: number, gain: number, q = 1): EqBand => ({ type, frequency, gain, q });

const PRESETS = {
  flat: { preampDb: 0, bands: [] },
  rock: { preampDb: -6, bands: [band("lowshelf", 110, 4), band("peaking", 500, -2, 0.9), band("highshelf", 4200, 3)] },
  jazz: { preampDb: -4, bands: [band("lowshelf", 130, 2), band("peaking", 1000, 1.5, 0.8), band("highshelf", 5200, 2)] },
  pop: { preampDb: -5, bands: [band("lowshelf", 100, 2), band("peaking", 1800, 3, 0.9), band("highshelf", 7000, 1)] },
  classical: { preampDb: -4, bands: [band("lowshelf", 140, 1.5), band("peaking", 650, -1.5, 0.8), band("highshelf", 6000, 2)] },
} satisfies Record<string, Preset>;

function EqNumber({ label, value, limits, step, onChange, disabled }: {
  label: string;
  value: number;
  limits: { min: number; max: number };
  step: number;
  onChange: (value: number) => void;
  disabled?: boolean;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <Field label={label}>
      <input
        type="number" className="input w-full tabular-nums" min={limits.min} max={limits.max} step={step}
        value={draft ?? value} disabled={disabled}
        onFocus={() => setDraft(String(value))}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={(e) => {
          const next = limitEq(e.currentTarget.valueAsNumber, limits, value);
          setDraft(null);
          if (next !== value) onChange(next);
        }}
        onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
      />
    </Field>
  );
}

export function PlayerEqualizer({ sampleRate, onAdvanced, settings, onChange, volume, onVolume, available, onClose, editing = false, initialName = "" }: {
  onAdvanced?: () => void;
  sampleRate?: number | null;
  editing?: boolean;
  initialName?: string;
  settings: EqSettings;
  onChange: (settings: EqSettings) => void;
  volume: number;
  onVolume: (volume: number) => void;
  available: boolean;
  onClose: () => void;
}) {
  const t = useT();
  const store = useEqPresets();
  const previous = useRef<EqSettings | null>(null);
  const change = useRef(onChange);
  change.current = onChange;
  useEffect(() => () => {
    if (previous.current) change.current(previous.current);
  }, []);
  const { presets } = store;
  const [name, setName] = useState("");
  const names = {
    flat: t("player.eqFlat"), rock: t("player.eqRock"), jazz: t("player.eqJazz"),
    pop: t("player.eqPop"), classical: t("player.eqClassical"),
  };
  const filterLabels = {
    peaking: t("player.eqPeaking"), lowshelf: t("player.eqLowShelf"), highshelf: t("player.eqHighShelf"),
  };
  const matches = (preset: Preset) => preset.preampDb === settings.preampDb
    && preset.bands.length === settings.bands.length && preset.bands.every((b, i) => {
      const current = settings.bands[i]!;
      return b.type === current.type && b.frequency === current.frequency && b.gain === current.gain && b.q === current.q;
    });
  const presetName = name.trim();
  const existing = presets.find((p) => presetKey(p.name) === presetKey(presetName));

  const builtin = Object.entries(PRESETS).find(([, preset]) => matches(preset))?.[0];
  const [source, setSource] = useState(() => {
    if (editing) return presets.find(p => p.name === initialName);
    // A matching sound alone cannot identify the original when two profiles share a curve.
    const candidates = presets.filter(matches);
    return !builtin && candidates.length === 1 ? candidates[0] : undefined;
  });
  const [revision, setRevision] = useState(store.revision);
  const stale = !!source && store.revision !== revision;
  const select = (preset?: SavedPreset, nextRevision = store.revision) => {
    setSource(preset);
    setRevision(nextRevision);
    setName("");
  };
  const presetValue = source && !stale ? `saved:${source.name}` : builtin ?? "";
  const current = {
    name: source?.name || presetName || (builtin ? names[builtin as keyof typeof names] : t("player.eqModified")),
    bands: settings.bands, preampDb: settings.preampDb,
  };
  const applyPreset = (value: string) => {
    const saved = value.startsWith("saved:") ? presets.find((p) => p.name === value.slice(6)) : undefined;
    const preset = saved ?? PRESETS[value as keyof typeof PRESETS];
    if (!preset) return;
    select(saved);
    onChange({ ...settings, bands: preset.bands, preampDb: preset.preampDb });
  };
  const replaceBand = (index: number, changes: Partial<EqBand>) => {
    onChange({ ...settings, bands: settings.bands.map((b, i) => i === index ? { ...b, ...changes } : b) });
  };
  const invalid = existing ? t("eqFile.duplicate-name") : [...presetName].length > MAX_EQ_PRESET_NAME
    ? t("eqStore.length") : presets.length >= MAX_EQ_PRESETS ? t("eqFile.too-many-presets") : undefined;
  const save = (update: boolean) => {
    const preset = { ...current, name: update ? source!.name : presetName };
    store.save(update ? presets.map(p => p.name === preset.name ? preset : p) : [...presets, preset], {
      onSuccess: data => { select(preset, data.revision); toast(t("eqStore.saved")); },
    });
  };
  const controls = <>
      <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
        {!editing && <label className="flex items-center gap-2 pb-1.5 text-sm font-medium">
          <input type="checkbox" checked={settings.enabled} disabled={!available}
            onChange={(e) => onChange({ ...settings, enabled: e.target.checked })} />
          {t("player.eqEnabled")}
        </label>}
        <div className="flex min-w-0 max-w-full items-end gap-1">
          <Field className="min-w-0" label={t("player.eqPreset")}>
            <select className="select max-w-full" value={presetValue} onChange={(e) => applyPreset(e.target.value)}>
              <option value="" disabled>{t("player.eqModified")}</option>
              {Object.entries(names).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              {presets.map((p) => <option key={p.name} value={`saved:${p.name}`}>{p.name}</option>)}
            </select>
          </Field>
          {!onAdvanced && <EqPresetActions store={store} current={current} sampleRate={sampleRate}
            saved={stale ? undefined : presets.find(p => p.name === source?.name)} onSelect={select} />}
        </div>
        <EqNumber label={t("player.eqPreamp")} value={settings.preampDb} limits={EQ_LIMITS.preampDb}
          step={0.5} onChange={(preampDb) => onChange({ ...settings, preampDb })} />
      </div>
      {!available && <p role="status" className="text-sm text-zinc-500 dark:text-zinc-400">{t("player.eqUnavailable")}</p>}
      <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("player.eqHeadroom")}</p>
      <EqCurve settings={settings} rate={sampleRate} change={replaceBand} />
    </>;
  if (onAdvanced) return <div className="space-y-4">{controls}
    <Button onClick={onAdvanced} aria-haspopup="dialog">{t("player.advanced")}</Button>
  </div>;
  return (
    <Dialog
      open busy={store.pending} onClose={onClose} title={t("player.eqTitle")} size="lg" testId="player-eq"
      footer={<Button disabled={store.pending} onClick={onClose}>{t("common.close")}</Button>}
    >
      {controls}
      <ol className="space-y-2">
        {settings.bands.map((b, index) => (
          <li key={index} data-testid="eq-band"
            className="flex flex-wrap items-end gap-2 rounded-md border border-zinc-200 p-2 dark:border-zinc-700">
            <div className="min-w-32 basis-32 grow">
              <Field label={t("player.eqBand", { n: index + 1 })}>
                <select className="select w-full" value={b.type}
                  onChange={(e) => replaceBand(index, { type: e.target.value as EqBand["type"] })}>
                  {FILTER_TYPES.map((type) => <option key={type} value={type}>{filterLabels[type]}</option>)}
                </select>
              </Field>
            </div>
            <div className="min-w-24 basis-24 grow">
              <EqNumber label={t("player.eqFrequency")} value={b.frequency} limits={EQ_LIMITS.frequency}
                step={1} onChange={(frequency) => replaceBand(index, { frequency })} />
            </div>
            <div className="min-w-20 basis-20 grow">
              <EqNumber label={t("player.eqGain")} value={b.gain} limits={EQ_LIMITS.gain}
                step={0.5} onChange={(gain) => replaceBand(index, { gain })} />
            </div>
            <div className="min-w-20 basis-20 grow">
              <EqNumber label={t("player.eqQ")} value={b.q} limits={EQ_LIMITS.q}
                step={0.1} disabled={b.type !== "peaking"} onChange={(q) => replaceBand(index, { q })} />
            </div>
            <Button icon={X} variant="ghost" size="sm" aria-label={t("player.eqRemoveBand", { n: index + 1 })}
              onClick={() => onChange({ ...settings, bands: settings.bands.filter((_, i) => i !== index) })} />
          </li>
        ))}
      </ol>
      <Button icon={Plus} size="sm" disabled={settings.bands.length >= MAX_EQ_BANDS}
        onClick={() => onChange({ ...settings, bands: [...settings.bands, DEFAULT_BAND] })}>
        {t("player.eqAddBand")}
      </Button>
      <div className="flex flex-wrap items-end gap-2 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        {source && <Button disabled={store.busy || stale || matches(source)} onClick={() => save(true)}>{t("player.eqUpdatePreset")}</Button>}
        <Field label={t("player.eqPresetName")} error={invalid}>
          <input className="input max-w-full" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Button onClick={() => save(false)} disabled={!presetName || store.busy || !!invalid}>{source ? t("eqStore.saveAs") : t("player.eqSavePreset")}</Button>
      </div>
      {stale && <Alert tone="error">{t("eqStore.stale")}</Alert>}
      {store.error && <Alert tone="error">{store.error.message}</Alert>}
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("eqStore.shared")}</p>
      {!editing && <BrowserPresets store={store} />}
      <EqFiles editor={{
        sampleRate,
        load: (preset) => {
          select();
          setName(preset.name);
          onChange({ bands: preset.bands, preampDb: preset.preampDb, enabled: false });
        },
        monitor: editing || !available ? undefined : (next) => {
          if (next) {
            previous.current ??= settings;
            onChange(next);
          } else if (previous.current) {
            onChange(previous.current);
            previous.current = null;
          }
        },
      }} />
      {!editing && <Field label={t("player.eqVolume", { n: Math.round(volume * 100) })}>
        <input type="range" className="w-full max-w-64 accent-indigo-600" min={0} max={100} step={1}
          value={Math.round(volume * 100)} onChange={(e) => onVolume(Number(e.target.value) / 100)} />
      </Field>}
    </Dialog>
  );
}

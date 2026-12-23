import { EqNumber, FilterSettings } from "./FilterSettings";
import { EqFiles, EqPresetActions } from "./EqFiles";

import { useState, useRef, useEffect } from "react";
import {
  EQ_LIMITS, type EqBand, type EqSettings,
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

export function PlayerEqualizer({ embedded, onCompare, onProfileChange, bypass, onBypass, sampleRate, onAdvanced, settings, onChange, available, onClose, editing = false, initialName = "" }: {
  embedded?: boolean;
  onCompare?: () => void;
  onProfileChange?: (name: string) => void;
  onAdvanced?: () => void;
  sampleRate?: number | null;
  editing?: boolean;
  initialName?: string;
  settings: EqSettings;
  onChange: (settings: EqSettings) => void;
  bypass?: boolean;
  onBypass?: (original: boolean) => void;
  available: boolean;
  onClose: () => void;
}) {
  const t = useT();
  const store = useEqPresets();
  const previous = useRef<EqSettings | null>(null);
  const priorBypass = useRef(false);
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
  const [profileLoadKey, reload] = useState(0);
  const [baseline, setBaseline] = useState<Preset>(settings);
  const [revision, setRevision] = useState(store.revision);
  const stale = !!source && store.revision !== revision;
  const select = (preset?: SavedPreset, nextRevision = store.revision) => {
    setSource(preset);
    setBaseline(preset ?? settings);
    reload(k => k + 1);
    setRevision(nextRevision);
    setName("");
  };
  const presetValue = source && !stale ? `saved:${source.name}` : builtin ?? "";
  const current = {
    name: source?.name || presetName || (builtin ? names[builtin as keyof typeof names] : t("player.eqModified")),
    bands: settings.bands, preampDb: settings.preampDb,
  };
  const profileName = matches(baseline) ? current.name : t("player.eqModified");
  useEffect(() => onProfileChange?.(profileName), [profileName, onProfileChange]);
  const applyPreset = (value: string) => {
    const saved = value.startsWith("saved:") ? presets.find((p) => p.name === value.slice(6)) : undefined;
    const preset = saved ?? PRESETS[value as keyof typeof PRESETS];
    if (!preset) return;
    select(saved);
    setBaseline(preset);
    onChange({ ...settings, bands: preset.bands, preampDb: preset.preampDb });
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
              <optgroup label={t("player.builtins")}>
              {Object.entries(names).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </optgroup>
              {!!presets.length && <optgroup label={t("player.sharedProfiles")}>
              {presets.map((p) => <option key={p.name} value={`saved:${p.name}`}>{p.name}</option>)}
              </optgroup>}
            </select>
          </Field>
          {!onAdvanced && <EqPresetActions store={store} current={current} sampleRate={sampleRate}
            saved={stale ? undefined : presets.find(p => p.name === source?.name)} onSelect={select} />}
        </div>
        <EqNumber label={t("player.eqPreamp")} value={settings.preampDb} limits={EQ_LIMITS.preampDb}
          step={0.5} onChange={(preampDb) => onChange({ ...settings, preampDb })} />
      </div>
      {!available && <p role="status" className="text-sm text-zinc-500 dark:text-zinc-400">{t("player.eqUnavailable")}</p>}
      {!onAdvanced && <div className="flex flex-wrap items-center gap-2">
        <EqFiles editor={{
          sampleRate,
          load: (preset) => {
            select();
            setBaseline(preset);
            setName(preset.name);
            onChange({ bands: preset.bands, preampDb: preset.preampDb, enabled: false });
          },
          monitor: editing || !available ? undefined : (next) => {
            if (next) {
              previous.current ??= settings;
              priorBypass.current = !!bypass;
              onBypass?.(false);
              onChange(next);
            } else if (previous.current) {
              onChange(previous.current);
              onBypass?.(priorBypass.current);
              previous.current = null;
            }
          },
        }} />
        {onBypass && settings.enabled && available && <>
          <Button size="sm" variant={bypass ? "primary" : "secondary"} aria-pressed={!!bypass} onClick={() => onBypass(true)}>{t("spectrumSignal.original")}</Button>
          <Button size="sm" variant={!bypass ? "primary" : "secondary"} aria-pressed={!bypass} onClick={() => onBypass(false)}>{t("spectrumSignal.equalized")}</Button>
        </>}
        {onCompare && <Button size="sm" onClick={onCompare}>{t("comparison.eq")}</Button>}
      </div>}
      <FilterSettings key={profileLoadKey} settings={settings} rate={sampleRate} onChange={onChange} compact={!!onAdvanced} />
    </>;
  if (onAdvanced) return <div className="space-y-4">{controls}
    <Button onClick={onAdvanced} aria-haspopup="dialog">{t("player.advanced")}</Button>
  </div>;
  const body = <div className="space-y-3">
      {controls}
      <div className="flex flex-wrap items-end gap-2 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        {!matches(baseline) && <>
          <span className="text-xs" role="status">{t("player.unsavedEq")}</span>
          <Button variant="ghost" size="sm" onClick={() => {
            reload(k => k + 1);
            onChange({ ...settings, bands: baseline.bands, preampDb: baseline.preampDb });
          }}>{t("player.restoreEq")}</Button>
        </>}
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
    </div>;
  if (embedded) return body;
  return (
    <Dialog
      open busy={store.pending} onClose={onClose} title={t("player.eqTitle")} size="lg" testId="player-eq"
      footer={<Button disabled={store.pending} onClick={onClose}>{t("common.close")}</Button>}
    >
      {body}
    </Dialog>
  );
}

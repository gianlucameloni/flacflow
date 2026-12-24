import { ChevronDown, ChevronRight, Plus, RotateCcw, X } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import {
  DEFAULT_BAND, EQ_LIMITS, FILTER_TYPES, MAX_EQ_BANDS, limitEq, type EqBand, type EqSettings,
} from "../audio/equalizer";
import { useT } from "../i18n";
import { EqCurve } from "./EqCurve";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";

export function EqNumber({ label, value, limits, step, onChange, disabled }: {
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

/** Remount on preset load so each band can return to its own starting values. */
export function FilterSettings({ live, settings, rate, onChange, compact = false }: {
  live?: boolean;
  settings: EqSettings;
  rate?: number | null;
  onChange: (settings: EqSettings) => void;
  compact?: boolean;
}) {
  const t = useT();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [selected, select] = useState(0);
  const { bands } = settings;
  const originals = useRef(bands);
  const addButton = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLOListElement>(null);
  const pendingFocus = useRef<number | null>(null);
  useLayoutEffect(() => {
    const index = pendingFocus.current;
    if (index === null) return;
    pendingFocus.current = null;
    const field = list.current?.children[index]?.querySelector("select");
    (field ?? addButton.current)?.focus();
  }, [bands.length]);
  const filterLabels = {
    peaking: t("player.eqPeaking"), lowshelf: t("player.eqLowShelf"), highshelf: t("player.eqHighShelf"),
  };
  const replaceBand = (index: number, patch: Partial<EqBand>) => {
    onChange({ ...settings, bands: bands.map((b, i) => i === index ? { ...b, ...patch } : b) });
  };
  const updateRows = (next: EqBand[], initial: EqBand[], focus: number) => {
    originals.current = initial;
    pendingFocus.current = focus;
    onChange({ ...settings, bands: next });
    select(focus);
    setOpen(next.length > 0);
  };
  const remove = (index: number) => updateRows(
    bands.filter((_, i) => i !== index), originals.current.filter((_, i) => i !== index),
    Math.max(0, Math.min(index, bands.length - 2)),
  );
  const add = () => updateRows([...bands, DEFAULT_BAND], [...originals.current, DEFAULT_BAND], bands.length);

  return <div className="space-y-3">
    <EqCurve live={live} settings={settings} rate={rate} change={replaceBand} selected={selected} onSelect={select} compact={compact} />
    {!compact && <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button size="sm" variant="ghost" icon={open ? ChevronDown : ChevronRight} aria-controls={id}
          aria-expanded={open} disabled={!bands.length} onClick={() => setOpen(!open)}>
          {t("player.filterSettings", { n: bands.length })}
        </Button>
        <Button ref={addButton} size="sm" icon={Plus} disabled={bands.length >= MAX_EQ_BANDS} onClick={add}>
          {t("player.eqAddBand")}
        </Button>
      </div>
      <ol ref={list} id={id} hidden={!open} className="@container space-y-2">
        {bands.map((b, index) => {
          const label = t("player.eqBand", { n: index + 1 });
          return <li key={index} data-testid="eq-band" aria-current={index === selected} aria-label={label}
            onFocusCapture={() => select(index)} onPointerDown={() => select(index)}
            className="grid grid-cols-2 items-end gap-2 rounded-panel border border-zinc-200 p-2 aria-current:border-(--plot-current) aria-current:bg-(--surface-selected) aria-current:ring-1 aria-current:ring-(--plot-current) @lg:grid-cols-[1.4fr_1.2fr_1fr_1fr_auto] dark:border-zinc-700">
            <Field label={label}>
              <select className="select w-full" value={b.type}
                onChange={(e) => replaceBand(index, { type: e.target.value as EqBand["type"] })}>
                {FILTER_TYPES.map((type) => <option key={type} value={type}>{filterLabels[type]}</option>)}
              </select>
            </Field>
            <EqNumber label={t("player.eqFrequency")} value={b.frequency} limits={EQ_LIMITS.frequency}
              step={1} onChange={(frequency) => replaceBand(index, { frequency })} />
            <EqNumber label={t("player.eqGain")} value={b.gain} limits={EQ_LIMITS.gain}
              step={0.5} onChange={(gain) => replaceBand(index, { gain })} />
            <EqNumber label={t("player.eqQ")} value={b.q} limits={EQ_LIMITS.q}
              step={0.1} disabled={b.type !== "peaking"} onChange={(q) => replaceBand(index, { q })} />
            <div className="col-span-2 flex justify-end gap-1 @lg:col-span-1">
              <Button icon={RotateCcw} iconOnly variant="ghost" label={t("player.restoreBand", { n: index + 1 })}
                onClick={() => replaceBand(index, originals.current[index] ?? DEFAULT_BAND)} />
              <Button icon={X} iconOnly variant="ghost" label={t("player.eqRemoveBand", { n: index + 1 })}
                onClick={() => remove(index)} />
            </div>
          </li>;
        })}
      </ol>
    </>}
  </div>;
}

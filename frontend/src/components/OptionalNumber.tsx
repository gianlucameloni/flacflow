import { useEffect, useId, useState } from "react";
import { useT } from "../i18n";
import { RestoreDefault } from "./SettingsShell";
import { Field } from "./ui/Field";

export function useOptionalNumber(saved: number, fallback: number, max: number, last?: number | null) {
  const initial = saved || (last && last > 0 && last <= max ? last : fallback);
  const [enabled, setEnabled] = useState(saved > 0);
  const [text, setText] = useState(String(initial));
  const reset = () => {
    setEnabled(saved > 0);
    setText(String(initial));
  };
  useEffect(reset, [saved, initial]);
  const number = /^\d+$/.test(text.trim()) ? Number(text) : NaN;
  const valid = number >= 1 && number <= max;
  const value = enabled ? number : 0;
  return {
    enabled, text, value, max, reset, setText,
    valid: !enabled || valid,
    dirty: value !== saved,
    shorter: enabled && valid && (saved === 0 || number < saved),
    toggle(on: boolean) {
      if (!valid) setText(String(initial));
      setEnabled(on);
    },
    restore(value: number) {
      setEnabled(value > 0);
      setText(String(value || fallback));
    },
  };
}

type Control = ReturnType<typeof useOptionalNumber>;

export function CheckThreshold({ control, title, label, hint, error, defaultValue, id }: {
  control: Control; title: string; label: string; hint: string; error: string; defaultValue: number; id: string;
}) {
  return <div className="space-y-2">
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={control.enabled} onChange={e => control.toggle(e.target.checked)} data-testid={`${id}-enabled`} />
      {title}
    </label>
    <Field label={label} hint={hint} error={control.valid ? undefined : error}>
      <input className="input w-28 tabular-nums" inputMode="numeric" data-testid={id} aria-label={label}
        disabled={!control.enabled} value={control.text} onChange={e => control.setText(e.target.value)} />
    </Field>
    <RestoreDefault onClick={() => control.restore(defaultValue)} disabled={control.value === defaultValue} testId={`${id}-default`} />
  </div>;
}

export function HistoryDuration({ control, label, defaultValue, id, busy }: {
  control: Control; label: string; defaultValue: number; id: string; busy?: boolean;
}) {
  const t = useT();
  const name = useId();
  return <fieldset className="min-w-0 space-y-2 text-sm" disabled={busy}>
    <legend className="font-medium">{label}</legend>
    <label className="flex items-center gap-2">
      <input type="radio" name={name} checked={!control.enabled} onChange={() => control.toggle(false)} data-testid={`${id}-forever`} />
      {t("settings.forever")}
    </label>
    <div className="flex flex-wrap items-center gap-2">
      <label className="flex items-center gap-2">
        <input type="radio" name={name} checked={control.enabled} onChange={() => control.toggle(true)}
          aria-label={t("settings.limitHistory")} data-testid={`${id}-limited`} />
        {t("settings.forDays")}
      </label>
      <input className="input w-24 tabular-nums" inputMode="numeric" aria-label={t("settings.historyDays")}
        data-testid={`${id}-days`} value={control.text} onChange={e => control.setText(e.target.value)}
        disabled={!control.enabled} aria-invalid={!control.valid} aria-describedby={control.valid ? undefined : name} />
      {t(Number(control.text) === 1 ? "tools.day" : "tools.days")}
    </div>
    {!control.valid && <p id={name} role="alert" className="text-xs text-red-700 dark:text-red-400">
      {t("settings.retentionInvalid", { n: control.max })}
    </p>}
    <RestoreDefault onClick={() => control.restore(defaultValue)} disabled={control.value === defaultValue} testId={`${id}-default`} />
  </fieldset>;
}

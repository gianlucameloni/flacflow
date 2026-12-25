import { Info } from "lucide-react";
import { useId, useRef } from "react";
import type { Matrix } from "../api/normalization";
import type { HintDestination, Tags } from "../api/types";
import { useT } from "../i18n";
import "./exportHint.css";

type Summary = { destination: HintDestination; effects: Set<string> }[];

// A destination may handle the same field differently across tracks.
export function exportHints(data: Matrix) {
  return summarizeHints(data.tracks, data.destinations);
}

export function summarizeHints(tracks: { id: number; after: Tags }[], destinations: HintDestination[]) {
  const hints = new Map<string, Summary>();
  const keys = new Map(tracks.map(tr => [tr.id, Object.keys(tr.after).map(k => k.toUpperCase())]));
  for (const destination of destinations) {
    const effects = new Map<string, Set<string>>();
    for (const output of destination.outputs) {
      for (const id of output.track_ids) {
        for (const key of keys.get(id) ?? []) {
          const values = effects.get(key) ?? new Set<string>();
          values.add(output.error ? "unknown" : output.effects?.[key] ?? "kept");
          effects.set(key, values);
        }
      }
    }
    for (const [key, values] of effects) {
      const summary = hints.get(key) ?? [];
      summary.push({ destination, effects: values });
      hints.set(key, summary);
    }
  }
  for (const [field, summary] of hints) {
    if (summary.every(row => row.effects.size === 1 && row.effects.has("kept"))) hints.delete(field);
  }
  return hints;
}

export function ExportHint({ field, summary }: { field: string; summary?: Summary }) {
  const t = useT();
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  if (!summary) return null;
  function show(button: HTMLButtonElement) {
    const el = panel.current;
    if (!el) return;
    el.showPopover();
    const rect = button.getBoundingClientRect();
    el.style.left = Math.max(8, Math.min(rect.left, innerWidth - el.offsetWidth - 8)) + "px";
    el.style.top = (rect.bottom + el.offsetHeight + 8 < innerHeight ? rect.bottom + 4 :
      Math.max(8, rect.top - el.offsetHeight - 4)) + "px";
  }
  const describe = (effect: string) => {
    switch (effect) {
      case "kept": case "pending": case "changed": case "excluded": case "unknown":
        return t(`norm.effect.${effect}`);
      default: return t("norm.effect.used", { tag: effect });
    }
  };
  return <span className="inline-block shrink-0">
    <button type="button" className="inline-flex p-1 align-middle rounded-chip hover:bg-zinc-500/15"
      aria-label={t("norm.effect.label", { tag: field })} aria-describedby={id} data-export-hint={field}
      onMouseEnter={e => show(e.currentTarget)} onFocus={e => show(e.currentTarget)} onClick={e => show(e.currentTarget)}
      onMouseLeave={e => { if (!e.currentTarget.matches(":focus")) panel.current?.hidePopover(); }}
      onBlur={() => panel.current?.hidePopover()}
      onKeyDown={e => {
        if (e.key === "Escape" && panel.current?.matches(":popover-open")) {
          e.preventDefault();
          e.stopPropagation();
          panel.current.hidePopover();
        }
      }}><Info size={15} /></button>
    <span popover="auto" role="tooltip" ref={panel} id={id} className="ff-export-hint">
      <strong>{t("norm.effect.label", { tag: field })}</strong>
      {summary.map(({ destination: d, effects }) =>
        <span className="block mt-2" key={d.profile_id + "-" + d.format}>
          <b>{d.profile} · {t.msg(d.label)}</b>
          <span className="block">{Array.from(effects, describe).join(" · ")}</span>
        </span>)}
    </span>
  </span>;
}

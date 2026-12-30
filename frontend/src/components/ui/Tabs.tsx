import { type KeyboardEvent, type ReactNode, useId, useRef } from "react";

export interface TabItem<T extends string> {
  value: T;
  label: ReactNode;
  disabled?: boolean;
  testId?: string;
}

function useArrowKeys<T extends string>(items: TabItem<T>[], value: T, onChange: (v: T) => void, manual = false) {
  const refs = useRef(new Map<T, HTMLButtonElement>());
  const onKeyDown = (e: KeyboardEvent) => {
    const enabled = items.filter((i) => !i.disabled);
    const idx = enabled.findIndex(i => manual ? refs.current.get(i.value) === e.target : i.value === value);
    let next = -1;
    if (e.key === "ArrowRight") next = (idx + 1) % enabled.length;
    else if (e.key === "ArrowLeft") next = (idx - 1 + enabled.length) % enabled.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = enabled.length - 1;
    if (next < 0) return;
    e.preventDefault();
    const target = enabled[next];
    if (!target) return;
    if (!manual) onChange(target.value);
    refs.current.get(target.value)?.focus();
  };
  return { refs, onKeyDown };
}

interface BaseProps<T extends string> {
  items: TabItem<T>[];
  value: T;
  onChange: (v: T) => void;
  label: string;
  className?: string;
}

/**
 * Accessible tablist (role tablist/tab, roving tabindex, arrow keys). Use <TabPanel> for the content.
 * Style "underline" for sub-tabs / page sections.
 */
export function Tabs<T extends string>({ items, value, onChange, label, idPrefix, className = "", manual = false }: BaseProps<T> & { idPrefix: string; manual?: boolean }) {
  const { refs, onKeyDown } = useArrowKeys(items, value, onChange, manual);
  return (
    <div role="tablist" aria-label={label} onKeyDown={onKeyDown} className={`flex gap-1 border-b border-zinc-200 dark:border-zinc-800 ${className}`}>
      {items.map((it) => {
        const active = it.value === value;
        return (
          <button
            key={it.value}
            ref={(el) => {
              if (el) refs.current.set(it.value, el);
              else refs.current.delete(it.value);
            }}
            type="button"
            role="tab"
            data-testid={it.testId}
            id={`${idPrefix}-tab-${it.value}`}
            aria-selected={active}
            aria-controls={`${idPrefix}-panel-${it.value}`}
            tabIndex={active ? 0 : -1}
            disabled={it.disabled}
            onClick={() => onChange(it.value)}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-1.5 text-sm font-medium transition-colors ${
              active
                ? "border-indigo-600 text-indigo-700 dark:border-indigo-400 dark:text-indigo-300"
                : "border-transparent text-zinc-600 hover:border-zinc-300 hover:text-zinc-900 dark:text-zinc-400 dark:hover:border-zinc-600 dark:hover:text-zinc-100"
            }`}
          >
            {it.label}
          </button>
        );
      })}
    </div>
  );
}

/** Panel for a <Tabs>/<Segmented> tab (pass the same idPrefix). */
export function TabPanel({ idPrefix, value, active, children, className = "" }: { idPrefix: string; value: string; active: boolean; children: ReactNode; className?: string }) {
  if (!active) return null;
  return (
    <div role="tabpanel" id={`${idPrefix}-panel-${value}`} aria-labelledby={`${idPrefix}-tab-${value}`} className={className}>
      {children}
    </div>
  );
}

/**
 * Pill-style switcher for one choice among a few. With `idPrefix` it is a real tablist (tabpanel linked via
 * aria-controls); with `buttons`, toggle buttons each reached by Tab, for a choice that acts at once
 * (playback, a mode of an editor); otherwise a radiogroup.
 */
export function Segmented<T extends string>({ items, value, onChange, label, idPrefix, className = "", size = "md", buttons = false }: Omit<BaseProps<T>, "value"> & { value: T | undefined; idPrefix?: string; size?: "sm" | "md"; buttons?: boolean }) {
  const { refs, onKeyDown } = useArrowKeys(items, value as T, onChange);
  const asTabs = idPrefix !== undefined;
  const useId_ = useId();
  return (
    <div
      role={asTabs ? "tablist" : buttons ? "group" : "radiogroup"}
      aria-label={label}
      onKeyDown={buttons ? undefined : onKeyDown}
      className={`inline-flex max-w-full flex-wrap rounded-control border border-zinc-300 p-0.5 dark:border-zinc-700 ${className}`}
    >
      {items.map((it) => {
        const active = it.value === value;
        return (
          <button
            key={it.value}
            ref={(el) => {
              if (el) refs.current.set(it.value, el);
              else refs.current.delete(it.value);
            }}
            type="button"
            role={asTabs ? "tab" : buttons ? undefined : "radio"}
            id={asTabs ? `${idPrefix}-tab-${it.value}` : `${useId_}-${it.value}`}
            aria-selected={asTabs ? active : undefined}
            aria-checked={asTabs || buttons ? undefined : active}
            aria-pressed={buttons ? active : undefined}
            data-testid={it.testId}
            aria-controls={asTabs ? `${idPrefix}-panel-${it.value}` : undefined}
            tabIndex={active || buttons ? 0 : -1}
            disabled={it.disabled}
            onClick={() => onChange(it.value)}
            className={`inline-flex items-center gap-1.5 rounded-[max(2px,calc(var(--radius-control)-2px))] font-medium transition-colors disabled:opacity-50 ${size === "sm" ? "px-2 py-0.5 text-xs" : "px-3 py-1 text-sm"} ${
              active ? "bg-indigo-600 text-(--on-accent)" : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
            }`}
          >
            {it.label}
          </button>
        );
      })}
    </div>
  );
}

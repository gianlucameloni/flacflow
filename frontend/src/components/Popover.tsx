import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

export interface Anchor {
  x: number;
  y: number;
  /** when anchored to an element: its bottom-left corner is (x, y) and `right` its right edge */
  right?: number;
}

export function anchorOf(el: Element): Anchor {
  const r = el.getBoundingClientRect();
  return { x: r.left, y: r.bottom + 2, right: r.right };
}

/** Floating panel positioned at a screen point, clamped to the viewport; closes on outside click / Esc. */
export function Popover({
  anchor,
  onClose,
  children,
  className = "",
  label,
  role = "menu",
  suspendKeys = false,
}: {
  role?: "menu" | "dialog";
  /** A nested interaction such as sorting currently owns the arrows and Escape. */
  suspendKeys?: boolean;
  anchor: Anchor;
  onClose: () => void;
  children: ReactNode;
  className?: string;
  label?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: anchor.x, top: anchor.y });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const left = Math.max(4, Math.min(anchor.x, window.innerWidth - w - 4));
    const top = Math.max(4, Math.min(anchor.y, window.innerHeight - h - 4));
    setPos({ left, top });
  }, [anchor.x, anchor.y]);
  // keyboard: focus moves into the menu and back to the trigger on close; arrows rove between menu items
  useEffect(() => {
    const el = ref.current;
    const prev = document.activeElement as HTMLElement | null;
    if (el && !el.contains(document.activeElement)) {
      const first = el.querySelector<HTMLElement>('[role="menuitem"]:not(:disabled), input:not(:disabled), button:not(:disabled), select:not(:disabled)');
      (first ?? el).focus({ preventScroll: true });
    }
    return () => {
      if (prev && prev.isConnected) prev.focus({ preventScroll: true });
    };
  }, []);
  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (suspendKeys || !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    const items = [...(ref.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not(:disabled)') ?? [])];
    if (items.length === 0) return;
    const i = items.indexOf(document.activeElement as HTMLElement);
    let next = i;
    if (e.key === "ArrowDown") next = i < 0 ? 0 : (i + 1) % items.length;
    else if (e.key === "ArrowUp") next = i < 0 ? items.length - 1 : (i - 1 + items.length) % items.length;
    else if (e.key === "Home") next = 0;
    else next = items.length - 1;
    e.preventDefault();
    items[next]?.focus();
  };
  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const key = (e: KeyboardEvent) => {
      if (!suspendKeys && e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    document.addEventListener("mousedown", down, true);
    document.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("mousedown", down, true);
      document.removeEventListener("keydown", key, true);
    };
  }, [onClose, suspendKeys]);
  return createPortal(
    <div
      ref={ref}
      role={role}
      tabIndex={-1}
      onKeyDown={onKeyDown}
      aria-label={label}
      style={{ position: "fixed", left: pos.left, top: pos.top }}
      className={`z-40 max-w-[calc(100vw-0.5rem)] max-h-[80vh] outline-none overflow-auto rounded-(--radius-dialog) border border-zinc-200 bg-white text-sm shadow-xl dark:border-zinc-700 dark:bg-zinc-900 ${className}`}
    >
      {children}
    </div>,
    document.body,
  );
}

export function MenuItem({
  children,
  onClick,
  danger,
  disabled,
  hint,
  "data-testid": testId,
}: {
  children: ReactNode;
  onClick: () => void;
  danger?: boolean;
  disabled?: boolean;
  hint?: string;
  "data-testid"?: string;
}) {
  return (
    <button
      role="menuitem"
      data-testid={testId}
      tabIndex={-1}
      disabled={disabled}
      onClick={onClick}
      className={`flex w-full items-center justify-between gap-6 px-3 py-1.5 text-left hover:bg-zinc-100 focus:bg-zinc-100 disabled:cursor-not-allowed disabled:opacity-40 dark:hover:bg-zinc-800 dark:focus:bg-zinc-800 ${
        danger ? "text-red-700 dark:text-red-400" : ""
      }`}
    >
      <span className="flex items-center gap-2">{children}</span>
      {hint && <span className="text-xs text-zinc-500 dark:text-zinc-400">{hint}</span>}
    </button>
  );
}

export function MenuSep() {
  return <div className="my-1 border-t border-zinc-200 dark:border-zinc-700" />;
}

export function MenuHeading({ children }: { children: ReactNode }) {
  return <div className="px-3 pb-0.5 pt-1.5 text-xs font-medium uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{children}</div>;
}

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
}: {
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
  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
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
  }, [onClose]);
  return createPortal(
    <div
      ref={ref}
      role="menu"
      aria-label={label}
      style={{ position: "fixed", left: pos.left, top: pos.top }}
      className={`z-40 max-h-[80vh] overflow-auto rounded-md border border-zinc-200 bg-white text-sm shadow-xl dark:border-zinc-700 dark:bg-zinc-900 ${className}`}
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
}: {
  children: ReactNode;
  onClick: () => void;
  danger?: boolean;
  disabled?: boolean;
  hint?: string;
}) {
  return (
    <button
      role="menuitem"
      disabled={disabled}
      onClick={onClick}
      className={`flex w-full items-center justify-between gap-6 px-3 py-1.5 text-left hover:bg-zinc-100 disabled:cursor-not-allowed disabled:opacity-40 dark:hover:bg-zinc-800 ${
        danger ? "text-red-700 dark:text-red-400" : ""
      }`}
    >
      <span>{children}</span>
      {hint && <span className="text-xs text-zinc-400">{hint}</span>}
    </button>
  );
}

export function MenuSep() {
  return <div className="my-1 border-t border-zinc-200 dark:border-zinc-700" />;
}

export function MenuHeading({ children }: { children: ReactNode }) {
  return <div className="px-3 pb-0.5 pt-1.5 text-xs font-medium uppercase tracking-wide text-zinc-400">{children}</div>;
}

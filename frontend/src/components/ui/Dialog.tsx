import { type ReactNode, useEffect, useId, useRef } from "react";

export type DialogSize = "sm" | "md" | "lg" | "full";

const SIZE: Record<DialogSize, string> = {
  sm: "max-w-md",
  md: "max-w-xl",
  lg: "max-w-4xl",
  full: "max-w-[min(96vw,1400px)]",
};

export interface DialogProps {
  open: boolean;
  /** called when the user dismisses the dialog (Esc); never while `busy` */
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  size?: DialogSize;
  /** right-aligned buttons: secondary first, primary last */
  footer?: ReactNode;
  /** an operation is running: Esc does not close */
  busy?: boolean;
  /** destructive confirmation: initial focus goes to the secondary (non-primary, non-danger) footer button */
  destructive?: boolean;
  children?: ReactNode;
  testId?: string;
  className?: string;
}

/**
 * The one modal: native <dialog> (focus trap + inert background via showModal), header with title and
 * subtitle, scrollable body, footer aligned right. Content is mounted only while open.
 */
export function Dialog({ open, onClose, title, subtitle, size = "md", footer, busy, destructive, children, testId, className = "" }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const openRef = useRef(open);
  openRef.current = open;
  const titleId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      if (destructive) {
        const sec = d.querySelector<HTMLElement>("[data-dialog-footer] button:not(.btn-danger):not(.btn-primary):not(:disabled)");
        sec?.focus();
      }
    }
    if (!open && d.open) d.close();
  }, [open, destructive]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      data-testid={testId}
      onCancel={(e) => {
        if (busy) e.preventDefault();
      }}
      onClose={() => {
        // fires for Esc and for our own d.close(); only the former is a user dismissal
        if (openRef.current) onClose();
      }}
      className={`m-auto max-h-[88vh] w-full flex-col rounded-lg border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/40 open:flex dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100 ${SIZE[size]} ${className}`}
    >
      {open && (
        <>
          <div className="border-b border-zinc-200 px-5 py-3 dark:border-zinc-700">
            <h2 id={titleId} className="text-lg font-semibold">
              {title}
            </h2>
            {subtitle && <p className="text-sm text-zinc-500 dark:text-zinc-400">{subtitle}</p>}
          </div>
          <div className="min-h-[60px] flex-1 space-y-3 overflow-auto px-5 py-4">{children}</div>
          {footer && (
            <div data-dialog-footer className="flex items-center justify-end gap-2 border-t border-zinc-200 px-5 py-3 dark:border-zinc-700">
              {footer}
            </div>
          )}
        </>
      )}
    </dialog>
  );
}

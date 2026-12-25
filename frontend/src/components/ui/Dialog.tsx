import { type ReactNode, useEffect, useId, useRef } from "react";

export type DialogSize = "sm" | "md" | "lg" | "xl" | "full";

const SIZE: Record<DialogSize, string> = {
  sm: "max-w-md",
  md: "max-w-xl",
  lg: "max-w-4xl",
  xl: "max-w-[min(96vw,60rem)]",
  full: "max-w-[min(96vw,1400px)]",
};

export interface DialogProps {
  open: boolean;
  /** called when the user dismisses the dialog (Esc); never while `busy` */
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  headerAside?: ReactNode;
  size?: DialogSize;
  /** right-aligned buttons: secondary first, primary last */
  footer?: ReactNode;
  /** Allow Enter from neutral focus to activate the sole primary footer action. */
  /** a footer without a primary action can mark the button for Enter with data-enter */
  enterPrimary?: boolean;
  /** an operation is running: Esc does not close */
  busy?: boolean;
  /** destructive confirmation: initial focus goes to the secondary (non-primary, non-danger) footer button */
  destructive?: boolean;
  children?: ReactNode;
  testId?: string;
  /** exposed as data-kind (e.g. which review is open) */
  dataKind?: string;
  className?: string;
}

function onBackdrop(event: React.MouseEvent<HTMLDialogElement>) {
  if (event.target !== event.currentTarget || event.button !== 0) return false;
  const { left, right, top, bottom } = event.currentTarget.getBoundingClientRect();
  return event.clientX < left || event.clientX >= right || event.clientY < top || event.clientY >= bottom;
}

// Clicking non-focusable content can leave focus on body in WebKit.
const modals: HTMLDialogElement[] = [];

function onEnter(event: KeyboardEvent) {
  const dialog = modals.at(-1);
  if (!dialog?.open || event.defaultPrevented || event.key !== "Enter" ||
      event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
      event.isComposing || event.keyCode === 229) return;
  const target = event.target;
  if (!(target instanceof HTMLElement)) return;
  if (target !== document.body && target.closest("dialog") !== dialog) return;
  // Holding Enter through a transition must never click the next button.
  if (event.repeat && target.closest("button")) {
    event.preventDefault();
    return;
  }
  if (event.repeat || !dialog.hasAttribute("data-enter-primary")) return;
  if (target !== document.body && target !== dialog &&
      !target.matches('[data-dialog-header] > h2, [data-dialog-body], input[type="radio"]:checked, [role="radio"][aria-checked="true"]')) return;
  if (target.isContentEditable) return;
  const actions = dialog.querySelectorAll<HTMLButtonElement>(":scope > [data-dialog-footer] button:is(.btn-primary, [data-enter])");
  const button = actions[0];
  if (actions.length !== 1 || !button || button.closest("dialog") !== dialog ||
      button.matches(":disabled, .btn-danger, .btn-danger-ghost") ||
      button.closest('[aria-disabled="true"], [aria-busy="true"], [inert]') ||
      !button.getClientRects().length || getComputedStyle(button).visibility !== "visible") return;
  event.preventDefault();
  button.click();
}

let saved = "";
function registerModal(dialog: HTMLDialogElement) {
  if (!modals.length) {
    saved = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
    document.addEventListener("keydown", onEnter);
  }
  modals.push(dialog);
  return () => {
    modals.splice(modals.indexOf(dialog), 1);
    if (!modals.length) {
      document.removeEventListener("keydown", onEnter);
      document.documentElement.style.overflow = saved;
    }
  };
}

/**
 * The one modal: native <dialog> (focus trap + inert background via showModal), header with title and
 * subtitle, scrollable body, footer aligned right. Content is mounted only while open.
 */
export function Dialog({ open, onClose, title, subtitle, headerAside, size = "md", footer, enterPrimary, busy, destructive, children, testId, dataKind, className = "" }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const startedOutside = useRef(false);
  const openRef = useRef(open);
  openRef.current = open;
  const titleId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      const trigger = document.activeElement;
      startedOutside.current = false;
      // WebKit can paint a keyboard outline on the first checkbox even on a mouse click.
      const initial = d.querySelector<HTMLElement>("[data-dialog-focus], [autofocus]")
        ?? d.querySelector<HTMLElement>("[data-dialog-header] h2");
      if (!destructive && initial) initial.autofocus = true;
      d.showModal();
      const unregister = registerModal(d);
      if (destructive) {
        const sec = d.querySelector<HTMLElement>("[data-dialog-footer] button:not(.btn-danger):not(.btn-primary):not(:disabled)");
        sec?.focus();
      }
      return () => {
        unregister();
        if (d.open) d.close();
        if (trigger instanceof HTMLElement && trigger.isConnected && document.activeElement === document.body)
          trigger.focus({ preventScroll: true });
      };
    }
    if (!open && d.open) d.close();
  }, [open, destructive]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      data-testid={testId}
      data-kind={dataKind}
      data-enter-primary={enterPrimary && !busy && !destructive ? "" : undefined}
      onPointerDown={(event) => {
        startedOutside.current = !busy && event.isPrimary && onBackdrop(event);
      }}
      onPointerCancel={() => { startedOutside.current = false; }}
      onClick={(event) => {
        const dismiss = startedOutside.current && !busy && onBackdrop(event);
        startedOutside.current = false;
        if (dismiss) onClose();
      }}
      onCancel={(e) => {
        if (e.target !== e.currentTarget) return;
        // Keep React in sync with Esc before any shortcut can reopen the dialog.
        e.preventDefault();
        if (!busy) onClose();
      }}
      onClose={(e) => {
        if (e.target !== e.currentTarget) return;
        // A delayed close event from a previous opening must not dismiss a reopened dialog.
        if (openRef.current && !e.currentTarget.open) onClose();
      }}
      className={`m-auto max-h-[88vh] w-full flex-col overflow-hidden rounded-dialog border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/40 open:flex dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100 ${SIZE[size]} ${className}`}
    >
      {open && (
        <>
          <div data-dialog-header className="wrap-anywhere border-b border-zinc-200 px-5 py-3 dark:border-zinc-700">
            <h2 id={titleId} tabIndex={-1} className="text-lg font-semibold">
              {title}
            </h2>
            {subtitle && <p className="text-sm text-zinc-500 dark:text-zinc-400">{subtitle}</p>}
            {headerAside && <div data-dialog-header-aside className="text-sm text-zinc-500 dark:text-zinc-400">{headerAside}</div>}
          </div>
          <div className="min-h-0 flex-auto space-y-3 overflow-auto overscroll-contain px-5 py-4" data-dialog-body>
            {children}
          </div>
          {footer && (
            <div data-dialog-footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-zinc-200 px-5 py-3 dark:border-zinc-700">
              {footer}
            </div>
          )}
        </>
      )}
    </dialog>
  );
}

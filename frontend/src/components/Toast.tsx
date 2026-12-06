import { useSyncExternalStore } from "react";

interface ToastItem {
  id: number;
  text: string;
  kind: "info" | "error";
  action?: { label: string; onClick: () => void };
}

let items: ToastItem[] = [];
let nextId = 1;
const listeners = new Set<() => void>();

function emit() {
  for (const l of listeners) l();
}

/** Show a transient message (bottom-right). */
export function toast(text: string, kind: "info" | "error" = "info", action?: ToastItem["action"]) {
  const id = nextId++;
  items = [...items, { id, text, kind, action }];
  emit();
  setTimeout(
    () => {
      items = items.filter((i) => i.id !== id);
      emit();
    },
    kind === "error" || action ? 7000 : 3500,
  );
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function Toaster() {
  const list = useSyncExternalStore(subscribe, () => items);
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2" role="status" aria-live="polite">
      {list.map((t) => (
        <div
          key={t.id}
          data-testid="toast"
          className={`pointer-events-auto rounded-md border px-3 py-2 text-sm shadow-lg ${
            t.kind === "error"
              ? "border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-200"
              : "border-zinc-200 bg-white text-zinc-800 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
          }`}
        >
          <span>{t.text}</span>
          {t.action && (
            <button
              className="ml-3 font-medium text-indigo-600 underline dark:text-indigo-400"
              data-testid="toast-action"
              onClick={() => {
                t.action?.onClick();
                items = items.filter((i) => i.id !== t.id);
                emit();
              }}
            >
              {t.action.label}
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

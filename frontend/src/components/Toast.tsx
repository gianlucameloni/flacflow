import { CircleAlert, Info, TriangleAlert } from "lucide-react";
import { useT } from "../i18n";
import { useSyncExternalStore } from "react";

export type ToastKind = "info" | "warn" | "error";

interface ToastItem {
  id: number;
  text: string;
  kind: ToastKind;
  action?: { label: string; onClick: () => void };
}

let items: ToastItem[] = [];
let nextId = 1;
const listeners = new Set<() => void>();

function emit() {
  for (const l of listeners) l();
}

/** Show a transient message (bottom-center, so it never covers the side panel). Problematic outcomes use "warn". */
export function toast(text: string, kind: ToastKind = "info", action?: ToastItem["action"]) {
  if (!text.trim()) return () => {};
  const id = nextId++;
  items = [...items, { id, text, kind, action }];
  emit();
  setTimeout(
    () => {
      items = items.filter((i) => i.id !== id);
      emit();
    },
    kind !== "info" || action ? 7000 : 3500,
  );
  return () => {
    items = items.map((item) => item.id === id ? { ...item, action: undefined } : item);
    emit();
  };
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function Toaster() {
  const translate = useT();
  const list = useSyncExternalStore(subscribe, () => items);
  return (
    <div className="pointer-events-none fixed bottom-[calc(1rem+var(--player-h,0px))] left-1/2 z-50 flex w-[min(28rem,calc(100vw-2rem))] -translate-x-1/2 flex-col gap-2">
      {list.map((t) => (
        <div
          key={t.id}
          role={t.kind === "error" ? "alert" : "status"}
          data-testid="toast"
          className={`pointer-events-auto rounded-(--radius-control) border px-3 py-2 text-sm shadow-lg ${
            t.kind === "error"
              ? "border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-200"
              : t.kind === "warn"
                ? "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200"
                : "border-zinc-200 bg-white text-zinc-800 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
          }`}
        >
          <button type="button" className="float-right ml-2 px-1" aria-label={translate("common.close")}
            onClick={() => { items = items.filter((item) => item.id !== t.id); emit(); }}>×</button>
          {t.kind === "error" ? <CircleAlert aria-hidden className="mr-2 inline" size={16} />
            : t.kind === "warn" ? <TriangleAlert aria-hidden className="mr-2 inline" size={16} />
              : <Info aria-hidden className="mr-2 inline" size={16} />}
          <span className="wrap-anywhere">{t.text}</span>
          {t.action && (
            <button
              className="link ml-3 font-medium underline"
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

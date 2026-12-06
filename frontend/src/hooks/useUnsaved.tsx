import { type ReactNode, createContext, useContext, useEffect, useRef, useSyncExternalStore } from "react";

/**
 * Settings save model: a long form registers itself here (`useFormGuard`) while mounted. The sticky bar
 * under the settings page lists the dirty forms and saves / discards them; leaving a tab or the route with
 * unsaved changes asks first.
 */
export interface GuardEntry {
  id: string;
  /** shown in the leave warning, e.g. «Profilo di export "Standard"» */
  label: string;
  dirty: boolean;
  saving: boolean;
  /** false disables «Salva» (invalid form) */
  valid: boolean;
  save: () => Promise<unknown>;
  discard: () => void;
}

const entries = new Map<string, GuardEntry>();
const listeners = new Set<() => void>();
let snapshot: GuardEntry[] = [];
const emit = () => {
  snapshot = [...entries.values()].filter((e) => e.dirty);
  for (const l of listeners) l();
};

/** Registers a form; call every render with its current state. */
export function useFormGuard(entry: GuardEntry) {
  const last = useRef<GuardEntry | null>(null);
  entries.set(entry.id, entry);
  useEffect(() => {
    const p = last.current;
    last.current = entry;
    if (!p || p.dirty !== entry.dirty || p.saving !== entry.saving || p.valid !== entry.valid || p.label !== entry.label) emit();
  });
  useEffect(() => {
    const id = entry.id;
    return () => {
      entries.delete(id);
      emit();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entry.id]);
}

export function useDirtyForms(): GuardEntry[] {
  return useSyncExternalStore(
    (l) => (listeners.add(l), () => listeners.delete(l)),
    () => snapshot,
  );
}

export const hasDirtyForms = () => [...entries.values()].some((e) => e.dirty);
export const discardAll = () => {
  for (const e of entries.values()) if (e.dirty) e.discard();
};
/** Saves every dirty form; resolves false when one failed. */
export async function saveAll(): Promise<boolean> {
  const res = await Promise.allSettled([...entries.values()].filter((e) => e.dirty).map((e) => e.save()));
  return res.every((r) => r.status === "fulfilled");
}

/** `leave(go)`: runs `go` now, or after the user's decision when a form has unsaved changes. */
const LeaveContext = createContext<(go: () => void) => void>((go) => go());
export const LeaveProvider = ({ leave, children }: { leave: (go: () => void) => void; children: ReactNode }) => <LeaveContext.Provider value={leave}>{children}</LeaveContext.Provider>;
export const useLeave = () => useContext(LeaveContext);

import { useLocation } from "@tanstack/react-router";
import { useLayoutEffect, useMemo, useRef } from "react";

// A bookmark opens the preferred view. Back and Forward reopen this particular
// visit, including when several entries have the same URL. Keep data tab-local.
const prefix = "flacflow.visit.";
const recent = new Map<string, unknown>();

function save(key: string, value: unknown) {
  recent.delete(key);
  recent.set(key, value);
  if (recent.size > 80) recent.delete(recent.keys().next().value!);
  try {
    const keys: string[] = JSON.parse(sessionStorage.getItem(prefix) ?? "[]");
    const next = keys.filter(k => k !== key);
    next.push(key);
    while (next.length > 80) sessionStorage.removeItem(prefix + next.shift());
    sessionStorage.setItem(prefix, JSON.stringify(next));
    sessionStorage.setItem(prefix + key, JSON.stringify(value));
  } catch { /* The in-memory copy still works when storage is disabled. */ }
}

function read<T>(key: string): T | undefined {
  if (recent.has(key)) return recent.get(key) as T;
  try {
    const raw = sessionStorage.getItem(prefix + key);
    if (raw) return JSON.parse(raw) as T;
  } catch { /* Ignore unavailable session storage. */ }
}

export function useVisit<T>(scope: string) {
  const id = useLocation({ select: loc => loc.state.__TSR_key ?? loc.state.key });
  return useMemo(() => {
    const key = scope + "." + id;
    return { initial: id ? read<T>(key) : undefined, save: (value: T) => { if (id) save(key, value); } };
  }, [scope, id]);
}

// Snapshot once on departure instead of writing to storage on every keystroke.
export function useRememberVisit<T>(visit: { save: (value: T) => void }, snapshot: () => T) {
  const latest = useRef(snapshot);
  useLayoutEffect(() => { latest.current = snapshot; });
  useLayoutEffect(() => {
    const remember = () => visit.save(latest.current());
    window.addEventListener("pagehide", remember);
    return () => {
      window.removeEventListener("pagehide", remember);
      remember();
    };
  }, [visit]);
}

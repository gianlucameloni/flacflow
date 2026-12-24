import { useQuery } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { api } from "../api/client";

export const listenersKey = ["library", "listeners"] as const;
const storageKey = "flacflow.listener";
const changed = "flacflow:listener";
let choice: number | undefined;
try { choice = Number(localStorage.getItem(storageKey)) || undefined; } catch { /* session only */ }

function subscribe(callback: () => void) {
  window.addEventListener(changed, callback);
  return () => window.removeEventListener(changed, callback);
}

export function selectListener(id: number) {
  choice = id;
  try { localStorage.setItem(storageKey, String(id)); } catch { /* session only */ }
  window.dispatchEvent(new Event(changed));
}

export function useListeners() {
  const preferred = useSyncExternalStore(subscribe, () => choice);
  const query = useQuery({ queryKey: listenersKey, queryFn: api.listeners, staleTime: 30_000 });
  const profiles = query.data ?? [];
  const active = profiles.find(row => row.id === preferred) ?? profiles[0];
  return { profiles, active, id: active?.id, error: query.error };
}

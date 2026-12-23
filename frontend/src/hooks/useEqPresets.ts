import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { EqSettings } from "../audio/equalizer";

export type SavedPreset = Pick<EqSettings, "bands" | "preampDb"> & { name: string };
export type PresetCollection = { presets: SavedPreset[]; revision: string };

export const presetKey = (name: string) => name.trim().normalize("NFC").toLowerCase();

export function useEqPresets() {
  const qc = useQueryClient();
  const key = ["settings", "eq-presets"];
  const query = useQuery({ queryKey: key, queryFn: api.eqPresets, retry: false });
  const save = useMutation({
    meta: { inline: true },
    mutationFn: (presets: SavedPreset[]) => api.saveEqPresets({ revision: query.data!.revision, presets }),
    onSuccess: (value) => qc.setQueryData(key, value),
    onError: () => { void query.refetch(); },
  });
  return { revision: query.data?.revision, presets: query.data?.presets ?? [], save: save.mutate, busy: !query.data || save.isPending,
    pending: save.isPending, error: save.error ?? query.error };
}

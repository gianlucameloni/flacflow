import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { api } from "../api/client";
import { pendingHistory, subscribeHistory } from "../api/historyQueue";
import type { HintDestination, Tags, TrackRow } from "../api/types";
import { summarizeHints } from "../components/ExportHint";

type Result = { tracks: TrackRow[]; hints: ReturnType<typeof summarizeHints> };

// Do not put tag values (especially lyrics) in a query key. The grid updates edited
// tag objects immutably, so unchanged rows can reuse their projections across filters.
export function useGridExportHints(rows: TrackRow[]) {
  // Integrity and analysis jobs replace row objects every few hundred milliseconds.
  // Leave the in-flight requests and any open tooltip alone when the tags are unchanged.
  const [tracks, setTracks] = useState(rows);
  useEffect(() => {
    setTracks(previous => previous.length === rows.length && previous.every((tr, i) =>
      tr.id === rows[i]?.id && tr.tags === rows[i]?.tags) ? previous : rows);
  }, [rows]);
  const pending = useSyncExternalStore(subscribeHistory, pendingHistory);
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const encoders = useQuery({ queryKey: ["encoder-profiles"], queryFn: api.encoderProfiles });
  const settings = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const loading = profiles.isLoading || encoders.isLoading || settings.isLoading;
  const cache = useMemo(() => new WeakMap<Tags, HintDestination[]>(),
    [profiles.data, encoders.data, settings.data?.intl_format]);
  const [result, setResult] = useState<Result>();
  useEffect(() => {
    if (loading || pending || !tracks.length) {
      setResult(undefined);
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    const missing = tracks.filter(tr => !cache.has(tr.tags));
    if (missing.length) setResult(undefined);
    async function project() {
      for (let i = 0; i < missing.length; i += 128) {
        const batch = missing.slice(i, i + 128);
        const { destinations } = await api.gridExportHints(batch.map(tr => tr.id), signal);
        if (signal.aborted) return;
        const byId = new Map(batch.map(tr => [tr.id, [] as HintDestination[]]));
        for (const dest of destinations) {
          for (const output of dest.outputs) {
            for (const id of output.track_ids) byId.get(id)?.push({ ...dest, outputs: [output] });
          }
        }
        for (const tr of batch) cache.set(tr.tags, byId.get(tr.id)!);
      }
      const merged = new Map<string, HintDestination>();
      for (const tr of tracks) {
        for (const dest of cache.get(tr.tags) ?? []) {
          const key = dest.profile_id + "-" + dest.format;
          const entry = merged.get(key) ?? { ...dest, outputs: [] };
          entry.outputs.push(...dest.outputs);
          merged.set(key, entry);
        }
      }
      const rows = tracks.map(tr => ({ id: tr.id, after: tr.tags }));
      setResult({ tracks, hints: summarizeHints(rows, [...merged.values()]) });
    }
    // Debounce typing. A failed projection must never prevent editing the grid.
    const timer = setTimeout(() => void project().catch(() => {
      if (!signal.aborted) setResult(undefined);
    }), missing.length ? 200 : 0);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [tracks, pending, cache, loading]);
  return result?.tracks === tracks ? result.hints : undefined;
}

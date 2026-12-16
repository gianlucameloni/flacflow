import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "../api/client";
import type { TrackRow } from "../api/types";
import { lookup } from "../grid/tags";
import { toastUndoable } from "../hooks/useHistory";
import type { TrackActions } from "../hooks/useTrackActions";
import { useT } from "../i18n";

// Match spelling differences only. Slashes, ampersands and commas remain significant.
function spelling(value: string) {
  return value.normalize("NFKC").toLowerCase().replace(/[\s\p{Dash_Punctuation}]+/gu, "");
}

function indexGenres(rows: { value: string; albums: number }[]) {
  const best = new Map<string, { value: string; albums: number }>();
  // The backend orders spellings by descending album count.
  for (const row of rows) {
    const key = spelling(row.value);
    if (key && !best.has(key)) best.set(key, row);
  }
  return best;
}

export function GenreSuggestions({ selected, actions }: { selected: TrackRow[]; actions: TrackActions }) {
  const t = useT();
  const qc = useQueryClient();
  const counts = useMemo(() => {
    const map = new Map<string, number>();
    for (const track of selected) {
      for (const genre of new Set(lookup(track.tags, "GENRE"))) map.set(genre, (map.get(genre) ?? 0) + 1);
    }
    return map;
  }, [selected]);
  const { data } = useQuery({
    queryKey: ["library", "genres"], queryFn: ({ signal }) => api.libraryGenres(signal),
    enabled: counts.size > 0, select: indexGenres, staleTime: 60_000,
  });

  async function replace(from: string, to: string) {
    const edits = selected.flatMap(track => {
      const current = lookup(track.tags, "GENRE");
      if (!current?.includes(from)) return [];
      // Merge only the spelling being corrected. Other values keep their original order and spelling.
      let found = false;
      const values = current.map(v => v === from ? to : v).filter(v => {
        if (v !== to) return true;
        if (found) return false;
        found = true;
        return true;
      });
      return [{ track_id: track.id, ops: [{ op: "set" as const, key: "GENRE", values }] }];
    });
    const result = await actions.edit(edits, { code: "label.op_set", params: { key: "GENRE" } });
    if (result) toastUndoable(qc, result, t("genre.changed", { from, to, tracks: t("count.track", { n: edits.length }) }));
  }

  if (!data?.size) return null;
  return [...counts].map(([from, tracks]) => {
    const match = data.get(spelling(from));
    if (!match || match.value === from) return null;
    return <button type="button" className="link block break-words text-left text-xs" key={from}
      onClick={() => void replace(from, match.value)}>
      {t("genre.suggest", { from, to: match.value, albums: t("count.album", { n: match.albums }), tracks: t("count.track", { n: tracks }) })}
    </button>;
  });
}

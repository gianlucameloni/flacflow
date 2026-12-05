import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";

export function useProviders() {
  return useQuery({ queryKey: ["providers"], queryFn: api.providers });
}

/** Provider selector for one album, with a chip offering the automatic suggestion. */
export function ProviderPicker({ album }: { album: AlbumSummary }) {
  const qc = useQueryClient();
  const providers = useProviders();
  const assign = useMutation({
    mutationFn: (provider_id: number | null) => api.assignProvider({ album_ids: [album.id], provider_id }),
    onSuccess: () => void qc.invalidateQueries(),
  });
  const list = providers.data?.providers ?? [];
  const showSuggestion =
    album.suggested_provider_id !== null && album.suggested_provider_id !== album.provider_id;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <select
        className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-900"
        value={album.provider_id ?? ""}
        disabled={assign.isPending}
        onChange={(e) => assign.mutate(e.target.value === "" ? null : Number(e.target.value))}
        aria-label="Provider"
      >
        <option value="">— nessuno —</option>
        {list.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
      {showSuggestion && (
        <button
          className="badge !bg-sky-100 !text-sky-800 hover:!bg-sky-200 dark:!bg-sky-900/40 dark:!text-sky-300"
          title={`Punteggio ${Math.round(album.suggestion_score * 100)}% — clic per accettare`}
          onClick={() => assign.mutate(album.suggested_provider_id)}
        >
          Suggerito: {album.suggested_provider_name} ✓
        </button>
      )}
    </div>
  );
}

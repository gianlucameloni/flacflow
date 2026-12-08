import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";

export function useProviders() {
  return useQuery({ queryKey: ["providers"], queryFn: api.providers });
}

/** Provider selector for one album, with a chip offering the automatic suggestion. */
export function ProviderPicker({ album }: { album: AlbumSummary }) {
  const t = useT();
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
        className="select w-auto"
        value={album.provider_id ?? ""}
        disabled={assign.isPending}
        onChange={(e) => assign.mutate(e.target.value === "" ? null : Number(e.target.value))}
        aria-label={t("common.provider")}
      >
        <option value="">{t("common.none")}</option>
        {list.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
      {showSuggestion && (
        <button
          className="badge badge-info hover:bg-sky-200 dark:hover:bg-sky-900/70"
          title={t("workspace.scoreClickToAccept", { score: Math.round(album.suggestion_score * 100), reason: album.suggestion_reason ? ` (${album.suggestion_reason})` : "" })}
          onClick={() => assign.mutate(album.suggested_provider_id)}
        >
          {t("workspace.suggested", { name: album.suggested_provider_name ?? "" })} <Check size={12} aria-hidden />
        </button>
      )}
      {showSuggestion && album.suggestion_reason && (
        <span className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="suggestion-reason">
          {t.msg(album.suggestion_reason)}
        </span>
      )}
      {album.provider_reason && (
        <span className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="provider-reason">
          {t("workspace.autoAssigned", { reason: t.msg(album.provider_reason) })}
        </span>
      )}
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Settings } from "lucide-react";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";

export function useProviders() {
  return useQuery({ queryKey: ["providers"], queryFn: api.providers });
}

/** The evidence for the provider on screen (why it was suggested or assigned), as one tooltip. */
export function providerEvidence(album: AlbumSummary, t: ReturnType<typeof useT>): string | undefined {
  const bits: string[] = [];
  if (album.provider_id === null && album.suggested_provider_id !== null)
    bits.push(t("workspace.scoreClickToAccept", { score: Math.round(album.suggestion_score * 100), reason: album.suggestion_reason ? ` (${t.msg(album.suggestion_reason)})` : "" }));
  if (album.provider_reason) bits.push(t("workspace.autoAssigned", { reason: t.msg(album.provider_reason) }));
  return bits.length ? bits.join("\n") : undefined;
}

const SUGGESTED = "suggested";

/**
 * Provider select of one album. An album without a provider shows its suggestion as the selected, labelled
 * "(suggerito)" entry: it is the provider the pipeline will use (and assign). The evidence is the tooltip only.
 */
export function ProviderPicker({ album }: { album: AlbumSummary }) {
  const t = useT();
  const qc = useQueryClient();
  const providers = useProviders();
  const assign = useMutation({
    mutationFn: (provider_id: number | null) => api.assignProvider({ album_ids: [album.id], provider_id }),
    onSuccess: () => void qc.invalidateQueries(),
  });
  const list = providers.data?.providers ?? [];
  const suggested = album.provider_id === null && album.suggested_provider_id !== null;
  const ruleProvider = album.provider_id ?? (suggested ? album.suggested_provider_id : null);
  return (
    <span className="inline-flex items-center gap-1">
    <select
      className="select w-full max-w-[12rem]"
      value={suggested ? SUGGESTED : (album.provider_id ?? "")}
      disabled={assign.isPending}
      title={providerEvidence(album, t)}
      onChange={(e) => assign.mutate(e.target.value === "" ? null : e.target.value === SUGGESTED ? album.suggested_provider_id : Number(e.target.value))}
      aria-label={t("workspace.rulesLabel")}
      data-testid="provider-select"
    >
      {suggested ? (
        <option value={SUGGESTED}>{t("rules.suggestedName", { name: album.suggested_provider_name ?? "" })}</option>
      ) : (
        <option value="">{t("common.none")}</option>
      )}
      {suggested && <option value="">{t("common.none")}</option>}
      {list.map((p) => (
        <option key={p.id} value={p.id} hidden={suggested && p.id === album.suggested_provider_id}>
          {p.name}
        </option>
      ))}
    </select>
    {ruleProvider !== null && (
      <Link
        to="/settings"
        search={{ tab: "albums", section: "rules", provider: String(ruleProvider) }}
        className="link shrink-0"
        title={t("settingsSec.rulesOfThisProvider")}
        aria-label={t("settingsSec.rulesOfThisProvider")}
        data-testid="provider-rules-link"
      >
        <Settings size={14} aria-hidden />
      </Link>
    )}
    </span>
  );
}

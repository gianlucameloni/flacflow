import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";
import { SettingsLink } from "./SettingsLink";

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
export const ruleProviderOf = (album: AlbumSummary) => album.provider_id ?? album.suggested_provider_id;

export function ProviderPicker({ album, hideEdit, compact }: { album: AlbumSummary; hideEdit?: boolean; compact?: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const providers = useProviders();
  const assign = useMutation({
    mutationFn: (provider_id: number | null) => api.assignProvider({ album_ids: [album.id], provider_id }),
    onSuccess: () => void qc.invalidateQueries(),
  });
  const list = providers.data?.providers ?? [];
  const suggested = album.provider_id === null && album.suggested_provider_id !== null;
  const ruleProvider = ruleProviderOf(album);
  const suggestion = t("rules.suggestedName", { name: album.suggested_provider_name ?? "" });
  const evidence = providerEvidence(album, t);
  const profile = t("workspace.profileNamed", { name: album.name ?? album.folder_name });
  return (
    <span className="inline-flex max-w-full items-center gap-1">
    <span className="relative min-w-0">
    <select
      className={compact
        ? `w-full max-w-36 cursor-pointer appearance-none truncate rounded-badge border py-1 pr-6 pl-2 text-xs font-medium ${suggested
            ? "border-dashed border-indigo-300 bg-indigo-50 text-indigo-800 dark:border-indigo-700 dark:bg-indigo-950 dark:text-indigo-200"
            : "border-zinc-200 bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800"}`
        : "select w-full max-w-[12rem]"}
      value={suggested ? SUGGESTED : (album.provider_id ?? "")}
      disabled={assign.isPending}
      title={compact ? [suggested ? suggestion : album.provider_name, evidence].filter(Boolean).join(" · ") : evidence}
      onChange={(e) => assign.mutate(e.target.value === "" ? null : e.target.value === SUGGESTED ? album.suggested_provider_id : Number(e.target.value))}
      aria-label={compact ? (suggested ? `${profile} · ${suggestion}` : profile) : t("workspace.rulesLabel")}
      data-testid="provider-select"
    >
      {suggested ? (
        <option value={SUGGESTED} hidden={compact}>{compact ? album.suggested_provider_name : suggestion}</option>
      ) : (
        <option value="">{t("common.none")}</option>
      )}
      {suggested && <option value="">{t("common.none")}</option>}
      {list.map((p) => (
        <option key={p.id} value={p.id} hidden={!compact && suggested && p.id === album.suggested_provider_id}>
          {p.name}
        </option>
      ))}
    </select>
    {compact && <ChevronDown size={13} aria-hidden className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2" />}
    </span>
    {ruleProvider !== null && !hideEdit && (
      <SettingsLink
        button
        iconOnly
        className={compact ? "btn-ghost" : undefined}
        search={{ tab: "albums", section: "rules", provider: String(ruleProvider) }}
        data-testid="provider-rules-link"
      >
        {t("settingsSec.rulesOfThisProvider")}
      </SettingsLink>
    )}
    </span>
  );
}

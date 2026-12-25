import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SettingsLink } from "./SettingsLink";
import { Info } from "lucide-react";
import { api } from "../api/client";
import type { AutoOptions, ExportRun } from "../api/types";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";
import { toast } from "./Toast";
import { Button } from "./ui/Button";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * After a clean run for a recognised provider, the cleanup page offers the automatic mode of that provider (only when
 * it is not enabled already): the next purchase of it could go from the source to the destinations with no one here.
 */
export function AutoModeSuggestion({ run }: { run: ExportRun }) {
  const t = useT();
  const qc = useQueryClient();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const enable = useMutation({
    mutationFn: (p: { id: number; auto: AutoOptions }) => api.patchProvider(p.id, { auto: p.auto }),
    onSuccess: (_d, p) => {
      void qc.invalidateQueries({ queryKey: ["providers"] });
      toast(t("export.autoEnabled", { name: providers.data?.providers.find((x) => x.id === p.id)?.name ?? "" }));
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const ids = new Set(run.albums.map((a) => a.album_id));
  const used = (albums.data ?? []).filter((a) => ids.has(a.id));
  const profile = profiles.data?.find((p) => p.name === run.profile_name);
  if (used.length === 0 || used.some((a) => a.provider_id === null) || !profile) return null;
  const todo = [...new Set(used.map((a) => a.provider_id as number))]
    .map((id) => providers.data?.providers.find((p) => p.id === id))
    .filter((p): p is NonNullable<typeof p> => !!p && !p.auto.enabled);
  if (todo.length === 0) return null;
  return (
    <div className="space-y-1" data-testid="auto-suggestion">
      {todo.map((p) => (
        <div key={p.id} className="flex flex-wrap items-center gap-2 rounded-control border border-sky-300 bg-sky-50 p-2 text-sm dark:border-sky-800 dark:bg-sky-950/30">
          <Info size={14} aria-hidden className="shrink-0" />
          <span className="min-w-0 flex-1 basis-52 wrap-anywhere">{t("export.couldBeAutomatic", { name: p.name })}</span>
          <Button size="sm" disabled={enable.isPending} data-testid="enable-auto" onClick={() => enable.mutate({ id: p.id, auto: { ...p.auto, enabled: true, export_profile_id: profile.id } })}>
            {t("export.enableAuto")}
          </Button>
          <SettingsLink search={{ tab: "automation", section: "auto" }} className="text-xs" data-testid="auto-options-link">
            {t("export.autoOptions")}
          </SettingsLink>
        </div>
      ))}
    </div>
  );
}


import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { DESTINATIONS, destLabel } from "../api/types";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { SettingsLink } from "./SettingsLink";
import { Button } from "./ui/Button";

export function FirstExportGuide({ onBrowse }: { onBrowse: () => void }) {
  const [dismissed, setDismissed] = usePersistentState("flacflow.firstExportGuideDismissed", false);
  const t = useT();
  return dismissed ? (
    <Button size="sm" variant="ghost" onClick={() => setDismissed(false)}>{t("firstExport.reopen")}</Button>
  ) : <Guide onBrowse={onBrowse} onDismiss={() => setDismissed(true)} />;
}

function Guide({ onBrowse, onDismiss }: { onBrowse: () => void; onDismiss: () => void }) {
  const t = useT();
  const config = useQuery({ queryKey: ["app-config"], queryFn: api.appConfig });
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const [profileId] = usePersistentState<number | null>("flacflow.exportProfile", null);
  const profile = profiles.data?.find((p) => p.id === profileId) ?? profiles.data?.[0];
  const destinations = profile ? DESTINATIONS.filter((d) => profile[d]?.enabled) : [];
  return (
    <section className="card space-y-3 p-4" aria-labelledby="first-export-title" data-testid="first-export-guide">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="first-export-title" className="text-base font-semibold">{t("firstExport.title")}</h2>
        <Button size="sm" variant="ghost" onClick={onDismiss}>{t("firstExport.dismiss")}</Button>
      </div>
      <ol className="grid list-decimal gap-4 pl-5 text-sm md:grid-cols-3 md:gap-8">
        <li className="space-y-1">
          <h3 className="font-medium">{t("firstExport.sourceTitle")}</h3>
          {config.data && (
            <p className="break-all font-mono text-xs" data-testid="first-export-source">{config.data.source_path}</p>
          )}
          {config.data?.source_exists === false && <p className="text-amber-700 dark:text-amber-400">{t("firstExport.sourceMissing")}</p>}
          <p>{t("firstExport.sourceHelp")}</p>
          <button type="button" className="link" onClick={onBrowse}>{t("purchases.browseSource")}</button>
        </li>
        <li className="space-y-1">
          <h3 className="font-medium">{t("firstExport.destTitle")}</h3>
          {profile && <p>{t("firstExport.profile", { name: profile.name })}</p>}
          {destinations.length > 0 && profile && (
            <ul className="space-y-1 text-xs" data-testid="first-export-destinations">
              {destinations.map((d) => (
                <li key={d} className="flex flex-wrap gap-x-2">
                  <span>{destLabel(d, undefined, profile.opus)}</span>
                  {profile[d].base_path ? <code className="break-all">{profile[d].base_path}</code> : t("firstExport.noFolder")}
                </li>
              ))}
            </ul>
          )}
          {profiles.isSuccess && destinations.length === 0 && <p>{t("firstExport.noDestinations")}</p>}
          {(config.error || profiles.error) && <p>{t("firstExport.unavailable")}</p>}
          <SettingsLink search={{ tab: "export", section: "profiles" }}>{t("firstExport.editProfiles")}</SettingsLink>
        </li>
        <li className="space-y-1">
          <h3 className="font-medium">{t("firstExport.previewTitle")}</h3>
          <p>{t("firstExport.previewHelp")}</p>
        </li>
      </ol>
      {config.data?.local === false && <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("firstExport.mounts")}</p>}
    </section>
  );
}

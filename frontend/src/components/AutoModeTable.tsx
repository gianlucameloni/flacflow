import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { SettingsLink as GearLink } from "./SettingsLink";
import { Fragment, useEffect, useState } from "react";
import { Link } from "@tanstack/react-router";
import { api } from "../api/client";
import type { AutoOptions, ProviderDef } from "../api/types";
import { useFormGuard } from "../hooks/useUnsaved";
import { useT } from "../i18n";
import { AutoModeEditor } from "./ProviderDetection";
import { SectionShell, SettingsLink, useGeneral } from "./SettingsShell";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { EmptyState } from "./ui/EmptyState";
import { QueryState } from "./ui/QueryState";

/** The editor of one provider's automatic mode: a form of its own (guard + save bar) that patches only `auto`. */
function AutoRowEditor({ provider }: { provider: ProviderDef }) {
  const t = useT();
  const qc = useQueryClient();
  const [auto, setAuto] = useState<AutoOptions>(provider.auto);
  useEffect(() => setAuto(provider.auto), [provider.auto]);
  const save = useMutation({
    meta: { inline: true },
    mutationFn: () => api.patchProvider(provider.id, { auto }),
    onSuccess: () => void qc.invalidateQueries(),
  });
  useFormGuard({
    id: `auto:${provider.id}`,
    label: t("settingsSec.autoOf", { name: provider.name }),
    dirty: JSON.stringify(auto) !== JSON.stringify(provider.auto),
    saving: save.isPending,
    valid: true,
    save: () => save.mutateAsync(),
    discard: () => setAuto(provider.auto),
  });
  return (
    <div className="space-y-2">
      <AutoModeEditor auto={auto} onChange={setAuto} />
      {save.error && <Alert tone="error">{save.error.message}</Alert>}
    </div>
  );
}

function AutoModeTable() {
  const t = useT();
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const general = useGeneral();
  const [open, setOpen] = useState<Set<number>>(new Set());
  if (!providers.data || !profiles.data || !general.data) return <QueryState of={[providers, profiles, general]} />;
  const list = providers.data?.providers ?? [];
  const profileList = profiles.data ?? [];
  const noArchiveFolder = !!general.data && !general.data.archive_dir;
  if (list.length === 0)
    return (
      <EmptyState title={t("settingsSec.autoEmptyTitle")}>
        {t.rich("settingsSec.autoEmptyText", { link: <SettingsLink group="albums" section="rules">{t("settingsNav.rules")}</SettingsLink> })}
      </EmptyState>
    );
  const profileName = (a: AutoOptions) => (a.export_profile_id === null ? profileList[0]?.name : profileList.find((p) => p.id === a.export_profile_id)?.name) ?? "—";
  const toggle = (id: number) =>
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  return (
    <div className="card relative overflow-x-auto" data-testid="auto-table">
      <table className="w-full min-w-[42rem] wrap-normal text-sm">
        <thead>
          <tr className="border-b border-zinc-200 text-left text-xs text-zinc-500 dark:border-zinc-700 dark:text-zinc-400">
            <th className="px-3 py-2">{t("common.provider")}</th>
            <th className="px-3 py-2">{t("settingsSec.autoColMode")}</th>
            <th className="px-3 py-2">{t("common.exportProfile")}</th>
            <th className="px-3 py-2">{t("settingsSec.autoColCleanup")}</th>
            <th className="px-3 py-2">{t("settingsSec.autoColWarnings")}</th>
            <th className="w-10 px-3 py-2">
              <span className="sr-only">{t("settingsSec.autoColEdit")}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {list.map((p) => {
            const expanded = open.has(p.id);
            const archiveMissing = p.auto.cleanup === "archive" && noArchiveFolder;
            return (
              <Fragment key={p.id}>
                <tr className="border-b border-zinc-100 last:border-0 dark:border-zinc-800" data-testid="auto-row" data-provider-id={p.id} data-enabled={p.auto.enabled}>
                  <td className="px-3 py-2 font-medium">{p.name}</td>
                  <td className="px-3 py-2">
                    <Badge tone={p.auto.enabled ? "ok" : "neutral"} data-testid="auto-row-state">
                      {t(p.auto.enabled ? (p.auto.assisted ? "autoAssisted.mode" : "settingsSec.autoOn") : "settingsSec.autoOff")}
                    </Badge>
                  </td>
                  <td className="px-3 py-2" data-testid="auto-row-profile">
                    {profileName(p.auto)}
                  </td>
                  <td className="px-3 py-2">
                    <span data-testid="auto-row-cleanup">{p.auto.cleanup === "archive" ? t("settings.archiveTheOriginals") : t("settings.leaveTheOriginals")}</span>
                    {archiveMissing && (
                      <div className="mt-0.5" data-testid="auto-row-no-archive">
                        <Badge tone="warn">{t("settingsSec.autoNoArchive")}</Badge>{" "}
                        <GearLink search={{ tab: "cleanup", section: "archive" }} className="text-xs">
                          {t("settingsSec.autoSetArchive")}
                        </GearLink>
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2" data-testid="auto-row-warnings">
                    {p.auto.allow_warnings ? t("common.yes") : t("common.no")}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <button
                      type="button"
                      className="rounded-chip p-1 hover:bg-zinc-100 dark:hover:bg-zinc-800"
                      aria-expanded={expanded}
                      aria-label={t("settingsSec.autoEditOf", { name: p.name })}
                      data-testid="auto-row-edit"
                      onClick={() => toggle(p.id)}
                    >
                      {expanded ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}
                    </button>
                  </td>
                </tr>
                {/* mounted while collapsed too: an edit in progress keeps its guard (and its unsaved bar) */}
                <tr hidden={!expanded} data-testid="auto-row-editor" data-provider-id={p.id}>
                  <td colSpan={6} className="border-b border-zinc-200 bg-zinc-50 px-4 py-3 dark:border-zinc-700 dark:bg-zinc-900/40">
                    <AutoRowEditor provider={p} />
                  </td>
                </tr>
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function AutoModeSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-auto"
      title={t("settingsNav.auto")}
      intro={t("settingsSec.autoIntro")}
      effect={t.rich("settingsSec.autoEffect", { link: <Link to="/tools/history" className="link">{t("settingsSec.autoEffectLink")}</Link> })}
    >
      <AutoModeTable />
    </SectionShell>
  );
}

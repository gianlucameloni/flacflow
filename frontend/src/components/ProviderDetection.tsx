import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { AutoOptions, Hints, HintsTest } from "../api/types";
import { regexError } from "./RuleForm";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { useT, type MessageKey } from "../i18n";

export const hintsInvalid = (h: Hints) =>
  !!regexError(h.file_regex) || !!regexError(h.folder_regex) || !!regexError(h.zip_regex) || h.tags.some((x) => !!regexError(x.regex));

function RegexInput({ label, value, onChange, hint, testId }: { label: string; value: string; onChange: (v: string) => void; hint?: string; testId?: string }) {
  const t = useT();
  const err = regexError(value);
  return (
    <Field label={label} hint={hint} error={err ? t("settings.invalidRegex", { err }) : undefined}>
      <input className={`input font-mono ${err ? "!border-red-500" : ""}`} value={value} spellCheck={false} data-testid={testId} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

/** Editable detection hints of a provider (DESIGN 14.10). */
export function HintsEditor({ hints, onChange }: { hints: Hints; onChange: (h: Hints) => void }) {
  const t = useT();
  const setTag = (i: number, patch: Partial<Hints["tags"][number]>) =>
    onChange({ ...hints, tags: hints.tags.map((h, j) => (j === i ? { ...h, ...patch } : h)) });
  return (
    <div className="space-y-3" data-testid="hints-editor">
      <div className="space-y-1.5">
        <div className="text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("settings.typicalTags")}</div>
        {hints.tags.length === 0 && <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.noTagsSpecified")}</p>}
        {hints.tags.map((h, i) => (
          <div key={i} className="flex flex-wrap items-start gap-2" data-testid="hint-tag">
            <input
              className="input w-40 font-mono"
              value={h.key}
              placeholder={t("settings.tagKeyPlaceholder")}
              aria-label={t("settings.tagName")}
              onChange={(e) => setTag(i, { key: e.target.value })}
            />
            <div className="min-w-48 flex-1">
              <input
                className={`input font-mono ${regexError(h.regex) ? "!border-red-500" : ""}`}
                value={h.regex}
                placeholder={t("settings.valueRegexPlaceholder")}
                aria-label={t("settings.valueRegex")}
                spellCheck={false}
                onChange={(e) => setTag(i, { regex: e.target.value })}
              />
              {regexError(h.regex) && <span className="text-xs text-red-700 dark:text-red-400">{t("settings.invalidRegex", { err: regexError(h.regex) ?? "" })}</span>}
            </div>
            <Button size="sm" variant="danger-ghost" icon={Trash2} aria-label={t("settings.removeTheTag")} onClick={() => onChange({ ...hints, tags: hints.tags.filter((_, j) => j !== i) })} />
          </div>
        ))}
        <Button size="sm" icon={Plus} onClick={() => onChange({ ...hints, tags: [...hints.tags, { key: "", regex: "" }] })} data-testid="hint-add-tag">
          {t("common.addTag")}
        </Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <RegexInput label={t("settings.fileNamesRegex")} value={hints.file_regex} onChange={(v) => onChange({ ...hints, file_regex: v })} hint={t("settings.onTheName")} testId="hint-file" />
        <RegexInput label={t("settings.albumPathRegex")} value={hints.folder_regex} onChange={(v) => onChange({ ...hints, folder_regex: v })} hint={t("settings.onTheFolder")} testId="hint-folder" />
        <RegexInput label={t("settings.zipNameRegex")} value={hints.zip_regex} onChange={(v) => onChange({ ...hints, zip_regex: v })} hint={t("settings.onTheZip")} testId="hint-zip" />
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t("settings.weightsATag")}
      </p>
    </div>
  );
}

const VERDICT: Record<HintsTest["albums"][number]["verdict"], { label: MessageKey; tone: "ok" | "info" | "neutral" | "warn" }> = {
  auto: { label: "settings.verdictAuto", tone: "ok" },
  suggested: { label: "settings.verdictSuggested", tone: "info" },
  other: { label: "settings.verdictOther", tone: "warn" },
  none: { label: "settings.verdictNone", tone: "neutral" },
};

/** «Prova sul workspace corrente»: what the (unsaved) hints would give on the open albums. */
export function HintsTester({ providerId, hints, hasWorkspace }: { providerId: number; hints: Hints; hasWorkspace: boolean }) {
  const t = useT();
  const test = useMutation({ meta: { inline: true }, mutationFn: () => api.testHints(providerId, hints) });
  return (
    <div className="space-y-2" data-testid="hints-tester">
      <div className="flex items-center gap-2">
        <Button size="sm" disabled={!hasWorkspace || test.isPending || hintsInvalid(hints)} onClick={() => test.mutate()} data-testid="hints-test">
          {t("settings.testOnThe")}
        </Button>
        {!hasWorkspace && <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.openAWorkspaceToTest")}</span>}
      </div>
      {test.error && <Alert tone="error">{test.error.message}</Alert>}
      {test.data && (
        <div className="space-y-1">
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            {t("settings.thresholdMargin", { threshold: test.data.threshold, margin: test.data.margin })}
          </p>
          <ul className="divide-y divide-zinc-100 rounded border border-zinc-200 text-sm dark:divide-zinc-800 dark:border-zinc-800">
            {test.data.albums.map((a) => (
              <li key={a.album_id} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 px-2 py-1" data-testid="hints-test-row">
                <span className="min-w-0 flex-1 truncate" title={a.name}>{a.name}</span>
                <span className="tabular-nums text-xs">{Math.round(a.score * 100)}%</span>
                <Badge tone={VERDICT[a.verdict].tone}>{t(VERDICT[a.verdict].label)}</Badge>
                {a.verdict === "other" && a.winner_name && <span className="text-xs text-zinc-500 dark:text-zinc-400">{a.winner_name}</span>}
                {a.reason && <span className="text-xs text-zinc-500 dark:text-zinc-400">{t.msg(a.reason)}</span>}
              </li>
            ))}
            {test.data.albums.length === 0 && <li className="px-2 py-1 text-xs text-zinc-500 dark:text-zinc-400">{t("settings.noAlbumsIn")}</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Automatic mode of a provider (DESIGN 14.11). */
export function AutoModeEditor({ auto, onChange }: { auto: AutoOptions; onChange: (a: AutoOptions) => void }) {
  const t = useT();
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const list = profiles.data ?? [];
  const archive = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const noArchive = auto.cleanup === "archive" && !!archive.data && !archive.data.archive_dir;
  return (
    <div className="space-y-3" data-testid="auto-mode">
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={auto.enabled} onChange={(e) => onChange({ ...auto, enabled: e.target.checked })} data-testid="auto-enabled" />
        {t("settings.automaticallyProcessNew")}
      </label>
      {auto.enabled && (
        <Field label={t("settingsSec.autoColMode")} hint={t("autoAssisted.settingHint")}>
          <select
            className="select"
            data-testid="auto-processing-mode"
            value={auto.assisted ? "assisted" : "automatic"}
            onChange={(e) => onChange({ ...auto, assisted: e.target.value === "assisted" })}
          >
            <option value="automatic">{t("autoAssisted.automatic")}</option>
            <option value="assisted">{t("autoAssisted.mode")}</option>
          </select>
        </Field>
      )}
      <div className={`grid gap-3 sm:grid-cols-2 ${auto.enabled ? "" : "opacity-60"}`}>
        <Field label={t("common.exportProfile")} hint={t("settings.ifYouDo")}>
          <select className="select" value={auto.export_profile_id ?? ""} aria-label={t("settings.automaticExportProfile")} data-testid="auto-profile" onChange={(e) => onChange({ ...auto, export_profile_id: e.target.value === "" ? null : Number(e.target.value) })}>
            <option value="">{list[0] ? t("settings.theFirstProfileNamed", { name: list[0].name }) : t("settings.theFirstProfile")}</option>
            {list.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("settings.cleanupAfterThe")} hint={t("settings.deletingTheOriginals")}>
          <select className="select" value={auto.cleanup} aria-label={t("settings.automaticCleanup")} data-testid="auto-cleanup" onChange={(e) => onChange({ ...auto, cleanup: e.target.value as AutoOptions["cleanup"] })}>
            <option value="keep">{t("settings.leaveTheOriginals")}</option>
            <option value="archive">{t("settings.archiveTheOriginals")}</option>
          </select>
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={auto.allow_warnings} onChange={(e) => onChange({ ...auto, allow_warnings: e.target.checked })} data-testid="auto-warnings" />
        {t("settings.exportEvenWith")}
      </label>
      {noArchive && <Alert tone="warn">{t("settings.noArchiveFolder")}</Alert>}
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t("settings.theWorkHappens")}
      </p>
    </div>
  );
}

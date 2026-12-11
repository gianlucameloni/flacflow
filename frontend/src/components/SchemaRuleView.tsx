import { useT } from "../i18n";
import { SettingsLink } from "./SettingsLink";
import { useGeneral } from "./SettingsShell";

/** The rules whose own tag list is replaced by the tag schema when `from_schema` is on (DESIGN 18.16). */
export const SCHEMA_RULES = ["tag_whitelist", "check_required", "check_consistency"] as const;

export const followsSchema = (ruleType: string | undefined, params: Record<string, unknown>): boolean =>
  (SCHEMA_RULES as readonly string[]).includes(ruleType ?? "") && params.from_schema === true;

function Chips({ title, tags, testId }: { title: string; tags: string[]; testId: string }) {
  return (
    <div data-testid={testId}>
      <div className="mb-1 text-xs font-medium text-zinc-700 dark:text-zinc-300">
        {title} ({tags.length})
      </div>
      <ul className="flex flex-wrap gap-1">
        {tags.map((k) => (
          <li key={k}>
            <code className="rounded bg-zinc-100 px-1.5 py-0.5 text-xs dark:bg-zinc-800" data-testid="schema-chip">
              {k}
            </code>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** What a rule that follows the schema really uses, read-only: the schema's tags (and the managed ones for the whitelist). */
export function EffectiveSchemaList({ ruleType }: { ruleType: string }) {
  const t = useT();
  const general = useGeneral();
  const d = general.data;
  if (!d) return null;
  const whitelist = ruleType === "tag_whitelist";
  if (ruleType === "check_consistency")
    return (
      <div className="space-y-2 rounded-md border border-zinc-200 p-3 dark:border-zinc-700" data-testid="schema-effective" data-rule={ruleType}>
        <Chips title={t("rule.fromSchema.albumWide")} tags={d.tag_schema.album} testId="schema-effective-album" />
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("rule.fromSchema.albumWideHint")}</p>
        <SettingsLink search={{ tab: "albums", section: "tags" }} data-testid="schema-effective-edit">
          {t("coverage.editSchema")}
        </SettingsLink>
      </div>
    );
  return (
    <div className="space-y-2 rounded-md border border-zinc-200 p-3 dark:border-zinc-700" data-testid="schema-effective" data-rule={ruleType}>
      <Chips title={t("settings.tagsRequired")} tags={d.tag_schema.required} testId="schema-effective-required" />
      <Chips title={t(whitelist ? "settings.tagsRecommended" : "rule.fromSchema.recommendedNote")} tags={d.tag_schema.recommended} testId="schema-effective-recommended" />
      {whitelist && d.tag_schema.keep.length > 0 && <Chips title={t("rule.fromSchema.keep")} tags={d.tag_schema.keep} testId="schema-effective-keep" />}
      {whitelist && <Chips title={t("rule.fromSchema.managed")} tags={d.managed_tags} testId="schema-effective-managed" />}
      {whitelist && (
        <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="schema-effective-note">
          {t("rule.fromSchema.intl")} {t("rule.fromSchema.removed")}
        </p>
      )}
      <SettingsLink search={{ tab: "albums", section: "tags" }} data-testid="schema-effective-edit">
        {t("coverage.editSchema")}
      </SettingsLink>
    </div>
  );
}

/** The tags a rule that follows the schema really uses now: what the manual list is prefilled with when it is switched off. */
export function useEffectiveParams(ruleType: string | undefined): Record<string, string[]> | null {
  const d = useGeneral().data;
  if (!d) return null;
  if (ruleType === "tag_whitelist") return { tags: [...new Set([...d.tag_schema.required, ...d.tag_schema.recommended, ...d.tag_schema.keep, ...d.managed_tags])] };
  if (ruleType === "check_required") return { tags: [...d.tag_schema.required], recommended: [...d.tag_schema.recommended] };
  if (ruleType === "check_consistency") return { tags: [...d.tag_schema.album] };
  return null;
}

/** One line for the rule card: «Follows the tag schema · 9 required, 3 recommended». */
export function SchemaSummary({ ruleType, params }: { ruleType: string; params: Record<string, unknown> }) {
  const t = useT();
  const general = useGeneral();
  const d = general.data;
  if (!followsSchema(ruleType, params) || !d) return null;
  return (
    <div className="truncate text-xs text-blue-700 dark:text-blue-400" data-testid="rule-schema-summary">
      {ruleType === "check_consistency"
        ? t("rule.fromSchema.summaryAlbum", { n: d.tag_schema.album.length })
        : t("rule.fromSchema.summary", { required: d.tag_schema.required.length, recommended: d.tag_schema.recommended.length })}
    </div>
  );
}

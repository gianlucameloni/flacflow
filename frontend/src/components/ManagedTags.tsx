import { useT } from "../i18n";
import { Badge } from "./ui/Badge";

export function Chips({ title, tags, testId, count = tags.length }: { title: string; tags: string[]; testId?: string; count?: number }) {
  return (
    <div data-testid={testId}>
      <div className="mb-1 text-xs font-medium text-zinc-700 dark:text-zinc-300">
        {title} ({count})
      </div>
      <ul className="flex flex-wrap gap-1">
        {tags.map((k) => (
          <li key={k}>
            <code className="rounded-chip bg-zinc-100 px-1.5 py-0.5 text-xs dark:bg-zinc-800" data-testid="schema-chip">
              {k}
            </code>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ManagedTags({ tags, testId }: { tags: string[]; testId: string }) {
  const t = useT();
  return (
    <div data-testid={testId} className="space-y-1">
      <Chips count={tags.length} title={t("rule.fromSchema.managed")} tags={tags.filter(k => !k.endsWith("_INTL"))} />
      <div className="flex flex-wrap items-center gap-1">
        {tags.filter(k => k.endsWith("_INTL")).map(k => (
          <code key={k} className="rounded-chip bg-zinc-100 px-1.5 py-0.5 text-xs dark:bg-zinc-800" data-testid="schema-chip">{k}</code>
        ))}
        <Badge tone="info">{t("settings.tagsManaged")}</Badge>
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="schema-effective-note">
        {t("rule.fromSchema.intl")}
      </p>
    </div>
  );
}

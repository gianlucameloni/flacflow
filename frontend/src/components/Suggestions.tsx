import { ImageUp, Languages, Maximize2 } from "lucide-react";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";
import { useKeepAsIs, useReview } from "./FindingAction";
import type { StatusItem } from "./statusModel";
import { Button } from "./ui/Button";

/** The review kind of a suggestion (statusModel: a note whose action opens a review panel). */
export const reviewKindOf = (it: StatusItem): string => (it.action?.type === "review" ? it.action.review_kind : "");

export const SUGGESTION_ICON = { intl_titles: Languages, cover: ImageUp } as const;
const iconOf = (kind: string) => SUGGESTION_ICON[kind as keyof typeof SUGGESTION_ICON] ?? Maximize2;

/**
 * One suggestion line of the «To review» strip (DESIGN 18.12): a clear reminder with «Not needed» to dismiss it.
 * Actual resolution happens inside the monolithic «Normalize album» flow directly above.
 */
export function SuggestionLine({ album, item: it, context }: { album: AlbumSummary; item: StatusItem; context?: React.ReactNode }) {
  const t = useT();
  const keep = useKeepAsIs(album);
  const kind = reviewKindOf(it);
  const Icon = iconOf(kind);
  return (
    <li className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm" data-testid="suggestion-item" data-key={it.key} data-kind={kind}>
      <Icon size={14} aria-hidden className="shrink-0 text-zinc-500 dark:text-zinc-400" />
      <span className="min-w-0">
        {context}{it.text} <span className="text-zinc-500 dark:text-zinc-400">· {t("status.suggestionTag")}</span>
      </span>
      {it.dismissible && (
        <Button size="sm" variant="ghost" disabled={keep.isPending} title={t("findings.notNeededHint")} data-testid="finding-keep" onClick={() => keep.mutate({ key: it.key })}>
          {t("findings.notNeeded")}
        </Button>
      )}
    </li>
  );
}

/** Icon-only badge next to the status pill of a list row: opens the album's monolithic normalization guide. */
export function SuggestionBadges({ album, items }: { album: AlbumSummary; items: StatusItem[] }) {
  const t = useT();
  const review = useReview(album.id);
  return (
    <>
      {items.map((it) => {
        const kind = reviewKindOf(it);
        const tip = kind === "intl_titles" ? t("suggestions.badge.intl_titles") : kind === "cover" ? t("suggestions.badge.cover") : t("suggestions.badge.other");
        return <Button key={it.key} iconOnly size="sm" variant="ghost" icon={iconOf(kind)} label={tip} data-testid="suggestion-badge" data-kind={kind} onClick={() => review("normalize")} />;
      })}
    </>
  );
}

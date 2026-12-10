import { X } from "lucide-react";
import { type ComponentType, useEffect, useRef } from "react";
import { useT } from "../i18n";
import { CoverReview } from "./CoverReview";
import { IntlTitlesReview } from "./IntlTitlesReview";
import { Button } from "./ui/Button";

/**
 * The review panel (DESIGN 18.9): a drawer on the right of the album page for findings that need a look before they
 * are resolved (a cover to choose, later the international titles). The track grid stays visible. A kind is one entry
 * of REVIEWS: the `review_kind` a finding's `review` action carries, a title key and a body component.
 */
export interface ReviewBodyProps {
  albumId: number;
  /** closes the panel (after the review is done or cancelled) */
  onClose: () => void;
  /** a release picked before the panel opened (`?release=`): the international titles lookup starts from it */
  release?: string;
}

export const REVIEWS = {
  cover: { title: "coverSearch.title", Body: CoverReview, wide: false },
  intl_titles: { title: "intlReview.title", Body: IntlTitlesReview, wide: true },
} as const satisfies Record<string, { title: "coverSearch.title" | "intlReview.title"; Body: ComponentType<ReviewBodyProps>; /** a table: the drawer is wider */ wide: boolean }>;

/** drawer width of a review with a table, and the page margin that leaves it room (AlbumPage) */
export const WIDE = "max-w-[40rem]";
export const reviewMargin = (kind: ReviewKind): string => (REVIEWS[kind].wide ? "sm:mr-[40.5rem]" : "sm:mr-[26.5rem]");

export type ReviewKind = keyof typeof REVIEWS;

export const isReviewKind = (k: unknown): k is ReviewKind => typeof k === "string" && k in REVIEWS;

export function ReviewPanel({ albumId, kind, onClose, release }: { albumId: number; kind: ReviewKind; onClose: () => void; release?: string }) {
  const t = useT();
  const ref = useRef<HTMLElement>(null);
  const { title, Body, wide } = REVIEWS[kind];
  useEffect(() => {
    ref.current?.focus();
  }, [kind]);
  return (
    <aside
      ref={ref}
      tabIndex={-1}
      role="complementary"
      aria-label={t(title)}
      data-testid="review-panel"
      data-kind={kind}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
      className={`fixed inset-y-0 right-0 z-30 flex w-full ${wide ? WIDE : "max-w-[26rem]"} flex-col border-l border-zinc-200 bg-white shadow-xl outline-none dark:border-zinc-700 dark:bg-zinc-900`}
    >
      <header className="flex items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 dark:border-zinc-700">
        <h2 className="text-base font-semibold">{t(title)}</h2>
        <Button iconOnly icon={X} variant="ghost" size="sm" label={t("review.close")} onClick={onClose} data-testid="review-close" />
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        <Body albumId={albumId} onClose={onClose} release={release} />
      </div>
    </aside>
  );
}

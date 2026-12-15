import { type ComponentType } from "react";
import { useT } from "../i18n";
import { CoverReview } from "./CoverReview";
import { IntlTitlesReview } from "./IntlTitlesReview";
import { OnlineFillReview } from "./OnlineFillReview";
import { Dialog, type DialogSize } from "./ui/Dialog";

/**
 * The review dialog (DESIGN 18.9): a large modal on the album page for the tools that go beyond editing tags
 * (choose a cover, look the international titles up; later the automatic fill of fields). The panel on the right of
 * the page stays for the tags of the selected tracks only. A kind is one entry of REVIEWS: the `review_kind` a
 * finding's `review` action carries, a title key, a body component and the dialog size. It opens from the URL
 * (`?review=<kind>`), so it can be linked and survives a reload.
 */
export interface ReviewBodyProps {
  albumId: number;
  /** closes the dialog (after the review is done or cancelled) */
  onClose: () => void;
  /** a release picked before the dialog opened (`?release=`): the international titles lookup starts from it */
  release?: string;
  /** the tag a finding opened the review for: the online fill lists that field first */
  field?: string;
  /** `validate`: the online fill also lists the present values that look different from the online data */
  mode?: string;
}

export const REVIEWS = {
  cover: { title: "coverSearch.title", Body: CoverReview, size: "lg" },
  intl_titles: { title: "intlReview.title", Body: IntlTitlesReview, size: "full" },
  online_fill: { title: "onlineFill.title", Body: OnlineFillReview, size: "full" },
} as const satisfies Record<string, { title: "coverSearch.title" | "intlReview.title" | "onlineFill.title"; Body: ComponentType<ReviewBodyProps>; size: DialogSize }>;

export type ReviewKind = keyof typeof REVIEWS;

export const isReviewKind = (k: unknown): k is ReviewKind => typeof k === "string" && k in REVIEWS;

export function ReviewPanel({ albumId, kind, onClose, release, field, mode }: { albumId: number; kind: ReviewKind; onClose: () => void; release?: string; field?: string; mode?: string }) {
  const t = useT();
  if (kind === "intl_titles") return <IntlTitlesReview key={albumId} albumId={albumId} onClose={onClose} release={release} />;
  const { title, Body, size } = REVIEWS[kind];
  return (
    <Dialog open onClose={onClose} title={t(title)} size={size} testId="review-panel" dataKind={kind}>
      <Body albumId={albumId} onClose={onClose} release={release} field={field} mode={mode} />
    </Dialog>
  );
}

import { useLayoutEffect, type Dispatch, type SetStateAction } from "react";
import type { IntlArtistCredit, ReviewCommit, ReviewContext } from "../api/types";

export const sections = ["online_fill", "intl_titles", "cover", "artists"] as const;
export type ReviewKind = typeof sections[number];
export type ReviewFilter = "identity" | "missing" | "conflicts" | "international" | "artists" | "art" | "all";

export interface DraftPart extends ReviewContext {
  chosen?: string | null;
  busy: boolean;
  nested?: boolean;
  edited?: boolean;
  edits?: ReviewCommit["edits"];
  intl_edits?: ReviewCommit["intl_edits"];
  artistSuggestions?: IntlArtistCredit[];
  cover?: ReviewCommit["cover"];
  replacements?: number;
  hidden?: number;
}

export type Parts = Partial<Record<ReviewKind, DraftPart>>;

export interface ReviewBodyProps {
  albumId: number;
  onClose: () => void;
  release: string;
  choose: (release: string) => void;
  field?: string;
  mode?: string;
  filter: ReviewFilter;
  changed: boolean;
  otherEdits: boolean;
  setParts: Dispatch<SetStateAction<Parts>>;
}

// The dialog only needs the selected changes, not all the provider results.
// Publish before paint so a newly unchecked field cannot be submitted by the footer.
export function useDraftPart(setParts: ReviewBodyProps["setParts"], kind: ReviewKind, part: DraftPart) {
  const snapshot = JSON.stringify(part);
  useLayoutEffect(() => {
    setParts((current) => ({ ...current, [kind]: JSON.parse(snapshot) as DraftPart }));
  }, [setParts, kind, snapshot]);
}

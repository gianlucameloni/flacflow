import type { IntlExportProjection, ReviewCommit, Tags } from "./types";

export interface AlbumContext {
  review_revision: string;
  decision_revision?: string;
  changed_fields?: Record<string, string[]>;
  changed_tracks?: number[];
  removed?: Record<number, string[]>;
  saved_release: string | null;
  schema: { required: string[]; recommended: string[]; album: string[] };
  precision: "year" | "full" | "keep";
  tags: Record<number, Tags>;
  version: string;
  draft: { decision_revision?: string; revision: string; decisions: string } | null;
}

export type Decision = ReviewCommit & {
  draft_version: string;
  local_edits: { tag: string; value: string; track_ids: number[]; source: "manual" | "consensus" }[];
};

export type Matrix = IntlExportProjection & {
  rules_provider?: { use_common: boolean; name: string | null; source: "assigned" | "suggested" | "none" };
  tracks: { id: number; before: Tags; after: Tags; rules: Tags }[];
  before: IntlExportProjection["destinations"];
};

import type { IntlExportProjection, ReviewCommit, Tags } from "./types";

export interface AlbumContext {
  review_revision: string;
  saved_release: string | null;
  schema: { required: string[]; recommended: string[]; album: string[] };
  precision: "year" | "full" | "keep";
  tags: Record<number, Tags>;
  version: string;
  draft: { revision: string; decisions: string } | null;
}

export type Decision = ReviewCommit & {
  draft_version: string;
  local_edits: { tag: string; value: string; track_ids: number[]; source: "manual" | "consensus" }[];
};

export type Matrix = IntlExportProjection & {
  tracks: { id: number; before: Tags; after: Tags; rules: Tags }[];
  before: IntlExportProjection["destinations"];
};

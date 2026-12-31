import type { MsgText } from "../i18n/core";
import type { AlbumDiff, IntlExportProjection, ReviewCommit, Tags } from "./types";

export type NameMode = "pair" | "style" | "adopt" | "fill";
export type NameScope = "artist" | "album" | "title";

export interface ExportDestinationSummary {
  profile: string;
  format: string;
  label: MsgText;
  intl_titles: string;
  artist_mode: string;
}

export type BarcodeStatus = "different" | "verified" | "format" | "checksum";

type PublicationHints = Record<string, {
  editable?: boolean;
  barcode_status?: BarcodeStatus;
  tag?: string; ids: number[]; value: string | null; conflict: boolean; sources: Record<string, string[]>;
}>;

export type RuleMode = boolean | "keep";

export type EditionSplit = { album: string; edition: string };

export interface RulePreview {
  risks?: Partial<Record<"publication" | "recording" | "stores" | "names", string[]>>;
  retained?: RulePreview;
  genre_subject?: [string, string];
  publication?: PublicationHints;
  edition_split?: EditionSplit | null;
  edition_hint?: string | null;
  review_revision: string;
  decision_revision: string;
  tags: Record<number, Tags>;
  removed: Record<number, string[]>;
  provider: { name: string | null; source: "assigned" | "suggested" | "none"; use_common: boolean };
  plan: AlbumDiff;
  changed_tracks: number[];
  changed_fields: Record<string, string[]>;
}

export interface AlbumContext {
  edition_labels?: string[];
  current_cover?: { width: number; height: number; size: number } | null;
  rule_preview?: RulePreview | null;
  online_fillable?: string[];
  intl_format?: string;
  export_destinations?: ExportDestinationSummary[];
  genre_subject?: [string, string];
  publication?: PublicationHints;
  edition_split?: EditionSplit | null;
  edition_hint?: string | null;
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
  draft: { include_rules?: RuleMode; decision_revision?: string; revision: string; decisions: string } | null;
}

export type Decision = ReviewCommit & {
  split_edition?: EditionSplit;
  genres?: GenreSelection;
  draft_version: string;
  include_rules?: RuleMode;
  local_edits: { tag: string; value: string; track_ids: number[]; source: "manual" | "consensus" | "alias" }[];
};

export type Matrix = IntlExportProjection & {
  changed_tracks?: number;
  picture_changes?: number;
  rules_provider?: { use_common: boolean; name: string | null; source: "assigned" | "suggested" | "none" };
  tracks: { id: number; before: Tags; after: Tags; rules: Tags }[];
  before: IntlExportProjection["destinations"];
};

export type GenreProvider = "musicbrainz" | "discogs" | "lastfm";
export interface GenreItem {
  value: string;
  sources: ("mbRelease" | "mbGroup" | "discogsStyle" | "discogsGenre" | "lastfm" | "manual")[];
  library: boolean;
}
export interface GenreSelection {
  mode: "add" | "replace";
  items: GenreItem[];
}
export interface GenreResults {
  items: (GenreItem & { broad: boolean })[];
  status: Partial<Record<GenreProvider, "ok" | "empty" | "credentials" | "error">>;
}

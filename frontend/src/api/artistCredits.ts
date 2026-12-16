export interface WorkspaceArtistCredit {
  original: string;
  parts: string[];
  fields: ("ARTIST" | "ALBUMARTIST")[];
  tracks: { id: number; album_id: number; title: string }[];
  existing_lists: { field: string; names: string[] }[];
  token: string;
}

export interface WorkspaceArtistCredits {
  workspace_id: number;
  multiple_album_ids: number[];
  pending: WorkspaceArtistCredit[];
}

export interface WorkspaceArtistDecision {
  workspace_id: number;
  original: string;
  token: string;
  separators: number[];
}

export interface CreditEdit {
  tag: "ARTIST" | "ALBUMARTIST";
  index: number;
  original: string;
  track_ids: number[];
  names: string[];
  joins: string[];
  international: string[];
  replace_plural?: boolean;
  variant_sources?: (string | null)[];
}

export interface AlbumCredit extends CreditEdit {
  parts: string[];
  separators: number[];
  artist_ids: string[];
  plural: string[];
  confirmed: boolean;
  ambiguous: boolean;
  plural_conflict: boolean;
  source_text?: string;
  suggested_international?: string[];
  whole_alternate?: string;
  roles?: string[];
  external_ids?: string[];
  origin?: "manual" | "layout" | "plural" | "source";
}

export interface AlbumCredits {
  review_revision: string;
  saved_release: string | null;
  credits: AlbumCredit[];
}

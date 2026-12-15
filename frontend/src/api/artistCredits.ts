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

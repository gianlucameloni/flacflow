export interface BrowseEntry {
  name: string;
  path: string;
  flac_count: number;
  capped: boolean;
  has_subdirs: boolean;
}

export interface BrowseResult {
  path: string;
  parent: string | null;
  name: string;
  direct_flac_count: number;
  entries: BrowseEntry[];
}

export interface Progress {
  stage: string;
  done: number;
  total: number;
  message: string;
}

export type WorkspaceStatus = "empty" | "loading" | "loaded" | "error";

export interface WorkspaceInfo {
  status: WorkspaceStatus;
  id?: number;
  root_rel?: string;
  name?: string;
  error?: string | null;
  warnings?: string[];
  album_count?: number;
  track_count?: number;
  progress?: Progress | null;
  can_undo?: boolean;
  can_redo?: boolean;
  undo_label?: string | null;
  redo_label?: string | null;
}

export interface AlbumSummary {
  id: number;
  folder_rel: string;
  folder_name: string;
  name: string | null;
  artist: string | null;
  year: string | null;
  track_count: number;
  disc_count: number;
  format: string;
  duration: number;
  cover: "embedded" | "file" | null;
  modified_tracks: number;
  warnings: string[];
}

export type Tags = Record<string, string[]>;

export interface PictureInfo {
  hash: string;
  type: number;
  description: string;
  mime: string | null;
  width: number;
  height: number;
  size: number;
}

export interface TrackView {
  id: number;
  album_id: number;
  position: number;
  rel_path: string;
  filename: string;
  disc_folder: string | null;
  suggested_disc: number | null;
  disc: number | null;
  sample_rate: number;
  bit_depth: number;
  channels: number;
  duration: number;
  size: number;
  tags: Tags;
  original_tags: Tags;
  modified: boolean;
  modified_keys: string[];
  pictures: PictureInfo[];
  original_pictures: PictureInfo[];
  pictures_modified: boolean;
}

export interface AlbumTracks {
  album: AlbumSummary;
  tracks: TrackView[];
}

import type { CreditEdit } from "./artistCredits";
import { msgText, translate, type Msg, type MsgText } from "../i18n/core";

export interface BrowseEntry {
  name: string;
  path: string;
  /** "zip": a ZIP archive that can be opened as a workspace (DESIGN 13.2) */
  kind: "folder" | "zip" | "cue";
  /** zip only: uncompressed size in bytes, and why it cannot be read (broken file) */
  size?: number;
  error?: MsgText | null;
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

export interface SourceAlbum {
  path: string;
  name: string;
  parent_rel: string;
  store: string;
  artist: string;
  artist_sort: string;
  album: string;
  date: string;
  year: number | null;
  genres: string[];
  from_tags: boolean;
  track_count: number;
  disc_count: number;
  size: number;
  mtime_ns: number;
  modified_at: string | null;
  source_kind: "lossless" | "lossy" | "mixed";
  hi_res: boolean;
  format_label: string;
  format_rank: number;
  sample_rate: number;
  bit_depth: number;
  bitrate: number | null;
  codec: string;
  cover_rel: string | null;
  state: PurchaseState;
  reason?: MsgText | null;
  auto?: PurchaseAuto | null;
}

export interface SourceStandaloneItem {
  kind: "zip" | "cue";
  path: string;
  name: string;
  parent_rel: string;
  size: number;
  mtime_ns: number;
  modified_at: string | null;
  track_count: number;
  capped: boolean;
  artist: string;
  album: string;
  year: number | null;
  error: MsgText | null;
  state: PurchaseState;
  reason?: MsgText | null;
  auto?: PurchaseAuto | null;
}

export interface SourceCatalog {
  albums: SourceAlbum[];
  standalone: SourceStandaloneItem[];
  genres: string[];
  last_check: string | null;
  interval_min: number;
  error: MsgText | null;
  found?: number;
}

export interface Progress {
  stage: string;
  done: number;
  total: number;
  message: MsgText;
}

export type WorkspaceStatus = "empty" | "loading" | "loaded" | "error";
export type IntlImportMode = "ask" | "restore" | "keep";

export interface WorkspaceInfo {
  status: WorkspaceStatus;
  id?: number;
  root_rel?: string;
  source_roots?: string[];
  source_kind?: "folder" | "zip" | "cue" | "mixed";
  intl_import_status?: "pending" | "skipped" | "done";
  assisted?: {
    provider: string;
    profile_id: number | null;
    status: AutomaticSimulation["status"];
    reason: MsgText;
  } | null;
  name?: string;
  created_at?: string;
  error?: MsgText | null;
  warnings?: MsgText[];
  album_count?: number;
  track_count?: number;
  progress?: Progress | null;
  can_undo?: boolean;
  /** edits no successful export carries: closing the workspace would discard them (DESIGN 14.1) */
  unexported_changes?: { tracks: number; albums: number };
  can_redo?: boolean;
  undo_label?: MsgText;
  undo_revision?: string | null;
  redo_label?: MsgText;
  redo_revision?: string | null;
}

export interface IntlImportPreview {
  token: string;
  restorable: number;
  skipped: number;
  page_size: number;
  rows: {
    track_id: number;
    rel_path: string;
    tag: string;
    primary: string[];
    original: string[];
    international: string[];
    restored_intl: string[];
    reason: "missing" | "multiple" | "combined" | "conflict" | "edited" | "cue" | null;
  }[];
}

export type IntegrityStatus = "pending" | "running" | "ok" | "corrupt" | "unverifiable" | "error";
export interface TrackIntegrity {
  stale?: boolean;
  status: IntegrityStatus;
  message: MsgText | null;
  checked_at: string | null;
}
export interface AlbumIntegrity {
  total: number;
  ok: number;
  corrupt: number;
  unverifiable: number;
  error: number;
  pending: number;
  running: number;
}
export interface IntegrityState {
  cancelling?: boolean;
  running: boolean;
  done: number;
  total: number;
  summary: AlbumIntegrity;
}

/** DR, true peak and clipping of a whole track (DESIGN 17.6); absent in analyses made before 1.5 */
export interface TrackLevels {
  dr: number | null;
  dr_channels: (number | null)[];
  blocks: number;
  peak_db: number | null;
  true_peak_db: number | null;
  clipped_runs: number;
}
export type Verdict = "hires_ok" | "cd_ok" | "inconclusive" | "upsampled" | "lossy_source" | "fake_24bit";
export interface AnalysisData {
  sample_rate: number;
  bit_depth: number;
  windows: number;
  rms_db: number | null;
  cutoff_hz: number | null;
  steepness_db_khz: number | null;
  brick_wall: boolean;
  reached_top: boolean;
  floor_db: number | null;
  mid_db: number | null;
  dynamic_db: number | null;
  bits: {
    nominal: number;
    effective: number | null;
    padded_bits: number | null;
    common_zero_bits: number | null;
    nonzero_samples: number;
    padded_fraction: number | null;
  };
  /** missing in old analyses (version 1): shown as a dash until the next forced analysis */
  levels?: TrackLevels;
  verdict: Verdict;
  confidence: "high" | "medium" | "low";
  findings: Verdict[];
  title: MsgText;
  explanation: MsgText;
}
/** `na`: a lossy source is never analysed (DESIGN 18.15) */
export type AnalysisStatus = "pending" | "running" | "done" | "error" | "na";
export interface TrackAnalysis {
  status: AnalysisStatus;
  message: MsgText | null;
  data: AnalysisData | null;
  checked_at: string | null;
}
export interface AlbumAnalysis {
  total: number;
  done: number;
  pending: number;
  running: number;
  error: number;
  /** lossy tracks: spectral analysis not applicable */
  na: number;
  suspects: number;
  worst: Verdict | null;
  majority: Verdict | null;
  counts: Record<Verdict, number>;
  by_finding: Record<Verdict, number>;
  levels: AlbumLevels;
}
export interface AlbumLevels {
  /** rounded-chip mean of the track DRs; null when no track has one */
  dr: number | null;
  dr_tracks: number;
  worst_tp_db: number | null;
  tp_over_tracks: number;
  clip_tracks: number;
  worst_clip_runs: number;
}
export interface AnalysisState {
  running: boolean;
  done: number;
  total: number;
  summary: AlbumAnalysis;
}

export interface LyricsSummary {
  found: number;
  synced: number;
  instrumental: number;
  not_found: number;
  errors: number;
  skipped_existing: number;
}
export interface LyricsState {
  running: boolean;
  done: number;
  total: number;
  current: string;
  summary: LyricsSummary;
  /** the finished job (null until one ran) */
  last: { summary: LyricsSummary; cancelled: boolean; error: MsgText | null; changeset: number | null } | null;
}
export interface LyricsRequest {
  scope: "all" | "albums" | "tracks";
  album_ids?: number[];
  track_ids?: number[];
  overwrite?: boolean;
}

export type SourceKind = "lossless" | "lossy" | "mixed";

export type PurchaseChoice = {
  token: string; action: "skip" | "both" | "clear" | "review"; suffix: string;
  pairs: Record<number, number | null>; library_id?: number;
};
export type PurchaseTrack = {
  channels?: number | null;
  review?: boolean;
  comparison?: { id: number; reason: "likely" | "alternate"; evidence: ("exact" | "base" | "similar" | "position" | "sequence" | "artist" | "duration" | "conflict")[] };
  suggestion?: number | null;
  id: number; title: string; disc: number; number: number | null; duration: number;
  format: string; cover: boolean; incomplete?: boolean; available: boolean; tags: Record<string, string[]>;
};
export type Publication = Record<string, {
  status: "complete" | "partial" | "conflict"; value: string | null; sources: Record<string, string[]>;
}>;
export type PurchaseComparison = {
  publication?: { incoming: Publication; indexed: Publication };
  album_id: number; library_id: number; left: (PurchaseTrack & { target: number | null; reason: string })[];
  right: PurchaseTrack[]; incoming: string[]; existing: string[]; available: boolean;
  cover?: boolean; identity: string; token: string; choice: PurchaseChoice | null;
};
export interface AlbumSummary {
  coverage?: { store_count?: number | null; store_duration?: number | null; different_duration?: number[]; discs: number[]; current_discs: number[]; rows: {
    disc: number; count: number; original: number[]; current: number[]; missing: number[];
    state: "complete" | "partial" | "unknown" | "conflict" | "inconsistent"; continuous: boolean;
  }[] };
  track_ids?: number[];
  tag_keys?: string[];
  tags_changed?: boolean;
  stale_purchase?: string | null;
  purchase_choice?: PurchaseChoice | null;
  rules_fill?: string[];
  rules_use_common?: boolean;
  normalization_applied?: boolean;
  normalization_status?: { include_rules?: boolean; step: number; visited?: number[]; stale: boolean; changed_tracks: number[] } | null;
  rule_conflicts?: number;
  rule_conflict_fields?: string[];
  has_liner_notes?: boolean;
  version_status?: "pending" | "excluded" | null;
  id: number;
  folder_rel: string;
  folder_name: string;
  name: string | null;
  artist: string | null;
  year: string | null;
  track_count: number;
  disc_count: number;
  /** a text, or a message for mixed formats */
  format: MsgText;
  duration: number;
  cover: "embedded" | "file" | null;
  /** formats of the original files (FLAC, ALAC, WAV, AIFF, DSD64...) most frequent first (DESIGN 17.2) */
  source_formats: string[];
  /** lossless files, lossy ones (MP3, AAC, Opus, Vorbis: loaded as they are, never re-encoded) or both (DESIGN 18.15) */
  source_kind: SourceKind;
  /** `FLAC 24 bit/96 kHz`, `MP3 320 kbps CBR`, `MP3 V0`, `AAC 256 kbps`, `Opus 160 kbps` */
  source_summary: MsgText;
  converted_from_dsd: boolean;
  /** visible notes on the conversion (32-bit reduced to 24, DSD rate) */
  notes: MsgText[];
  modified_tracks: number;
  /** the pipeline would still change tags of this album */
  pipeline_pending: boolean;
  provider_id: number | null;
  provider_name: string | null;
  suggested_provider_id: number | null;
  suggested_provider_name: string | null;
  suggestion_score: number;
  /** why the best provider was proposed ("tag COMMENT: bandcamp.com") */
  suggestion_reason: MsgText | null;
  /** why the provider was assigned by itself (null = chosen by the user) */
  provider_reason: MsgText | null;
  /** everything the album tells the user (DESIGN 18.9), dismissed ones included */
  findings: Finding[];
  /** open findings (not kept as is) per tier */
  tiers: Record<Tier, number>;
  integrity: AlbumIntegrity;
  analysis: AlbumAnalysis;
  /** tracks with edits that no successful export of this workspace carries (DESIGN 14.1) */
  unexported_changes: number;
  /** destination check (DESIGN 14.3): what is already where the export would write */
  dest_check: DestAlbumCheck | null;
}

export interface DestPresent {
  destination: Destination;
  label: MsgText;
  folder: string;
  files: string[];
  total: number;
}
export interface DestDuplicate {
  destination: Destination;
  label: MsgText;
  tracks: number;
  paths: string[];
  search: string;
  truncated: boolean;
}
export interface DestAlbumCheck {
  name: string;
  present: DestPresent[];
  duplicates: DestDuplicate[];
  /** source tracks without MD5 (not searchable for duplicates) and the album's track count */
  md5_missing?: number;
  md5_total?: number;
}
export interface DestCheckState {
  running: boolean;
  done: number;
  total: number;
  error: MsgText | null;
  profile_id: number | null;
  destinations: Destination[];
  signature: string;
  finished_at: number | null;
  albums: Record<string, DestAlbumCheck>;
  max_flac_scan: number;
}
export interface PlanDestCheck {
  state: "stale" | "running" | "done";
  albums: Record<string, DestAlbumCheck>;
  warnings: MsgText[];
}

/** One way to deal with a finding (backend core/findings.py): one POST, a review panel, or a field to go to. */
export interface ApplyAlternative {
  label: MsgText;
  params: Record<string, unknown>;
  done?: MsgText;
}
/** Any action may carry `secondary`: further actions shown after it («Suggest from online» next to «Fill TAG →»). */
interface ActionBase {
  label: MsgText;
  hint?: MsgText;
  secondary?: FindingAction[];
}
export type FindingAction =
  | (ActionBase & { type: "apply"; done?: MsgText; endpoint: string; params: Record<string, unknown>; alternatives?: ApplyAlternative[] })
  | (ActionBase & { type: "review"; review_kind: string; /** the field a review opens on (online fill) */ tag?: string })
  | (ActionBase & { type: "focus"; tag: string });

export interface Finding {
  /** stable for the same fact: «Keep as is» is stored under it */
  key: string;
  /** consequence of the finding (backend core/tiers.py): block | decision | note */
  tier: Tier;
  message: MsgText;
  scope: "album" | "tracks";
  track_ids?: number[];
  count: number;
  action?: FindingAction;
  dismissible: boolean;
  dismissed: boolean;
}

export type Severity = "info" | "warning" | "error";

/** Findings can block export, require a decision or provide information. */
export type Tier = "block" | "decision" | "note";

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
  integrity: TrackIntegrity;
  analysis: TrackAnalysis;
  /** a lossy source (DESIGN 18.15): `codec` is mp3 | aac | opus | vorbis; `format_label` e.g. `MP3 320 kbps CBR` */
  lossy: boolean;
  codec: string | null;
  bitrate: number | null;
  bitrate_mode: string | null;
  vbr_quality: number | null;
  format_label: string;
}

export interface AlbumTracks {
  album: AlbumSummary;
  tracks: TrackView[];
}

/** A track row in the all-tracks view (album info is denormalised by the backend). */
export interface TrackRow extends TrackView {
  album_name?: string;
  album_artist?: string | null;
  album_folder?: string;
}

export interface AllTracks {
  albums: {
    id: number;
    name: string | null;
    artist: string | null;
    folder_rel: string;
    folder_name: string;
    provider_id: number | null;
  }[];
  tracks: TrackRow[];
}

// ---- providers / rules

export interface RuleField {
  name: string;
  kind: "string" | "bool" | "enum" | "list[string]" | "regex" | "template";
  label: string;
  help: string;
  default: unknown;
  options: { value: string; label: string }[] | null;
}

export interface RuleTypeInfo {
  type: string;
  label: string;
  description: string;
  is_check: boolean;
  fields: RuleField[];
}

export interface RuleDef {
  id: number;
  provider_id: number | null;
  pipeline: "provider" | "common";
  position: number;
  type: string;
  params: Record<string, unknown>;
  enabled: boolean;
}

/** Detection hints of a provider (DESIGN 14.10). */
export interface TagHint {
  key: string;
  regex: string;
}
export interface Hints {
  tags: TagHint[];
  file_regex: string;
  folder_regex: string;
  zip_regex: string;
}

/** Automatic mode of a provider (DESIGN 14.11). */
export interface AutoOptions {
  enabled: boolean;
  assisted?: boolean;
  allow_warnings: boolean;
  export_profile_id: number | null;
  cleanup: "keep" | "archive";
}

export interface HintsTestAlbum {
  album_id: number;
  name: string;
  score: number;
  reason: MsgText | null;
  winner_id: number | null;
  winner_name: string | null;
  assigned: boolean;
  verdict: "auto" | "suggested" | "other" | "none";
}
export interface HintsTest {
  threshold: number;
  margin: number;
  albums: HintsTestAlbum[];
}

/** The automatic job in progress (DESIGN 14.11). */
export interface AutomaticSimulation {
  status: "ready" | "blocked" | "manual" | "needs_check";
  reason: MsgText;
  profile: string | null;
  cleanup: "keep" | "archive" | null;
  assisted?: boolean;
  allow_warnings: boolean | null;
  destinations: string[];
  warnings?: MsgText[];
  albums: {
    album_id: number;
    album: string;
    provider: string | null;
    items: number;
    rule_changes: number;
    reasons: MsgText[];
    outputs: { path: string; destination: string; exists: boolean }[];
  }[];
}

export interface AutomaticState {
  active: { path: string; name: string; stage: string } | null;
  queued: number;
}
export interface PurchaseAuto {
  status: "queued" | "running" | "done" | "needs_attention" | "prepared";
  reason: MsgText | null;
  provider: string | null;
  at: string;
}

export interface ProviderDef {
  id: number;
  name: string;
  use_common: boolean;
  hints: Hints;
  auto: AutoOptions;
  position: number;
  rules: RuleDef[];
}

export interface ProvidersResponse {
  providers: ProviderDef[];
  common: RuleDef[];
  /** rule types offered once to installations that predate them (DESIGN 17.5); empty = nothing to suggest */
  rule_suggestion: string[];
}

// ---- pipeline preview

export interface TagDiffEntry {
  kind: "added" | "changed" | "removed";
  key: string;
  old_key: string | null;
  old: string[];
  new: string[];
}

export interface ReviewCorrection {
  album_id: number;
  token: string;
  label: MsgText;
  values: { track_id: number; tags: TagDiffEntry[] }[];
}

export interface TrackDiff {
  track_id: number;
  filename: string;
  rel_path: string;
  title: string | null;
  tracknumber: string | null;
  tags: TagDiffEntry[];
  pictures: { before: { hash: string; type: number }[]; after: { hash: string; type: number }[] } | null;
}

export interface PlanWarning {
  track_id: number | null;
  rule: string;
  message: MsgText;
  severity: Severity;
  tier: Tier;
}

export interface RuleTrace {
  position: number;
  rule_id: number | null;
  rule_type: string;
  tracks: Pick<TrackDiff, "track_id" | "tags">[];
}

export interface AlbumDiff {
  rule_conflicts?: number;
  rule_conflict_fields?: string[];
  album_id: number;
  album_name: string;
  folder_rel: string;
  /** the provider the pipeline ran with (assigned, else suggested, or the user's choice) */
  provider_id: number | null;
  provider_name: string | null;
  provider_source: "assigned" | "suggested" | "chosen" | "none";
  assigned_provider_id: number | null;
  suggested_provider_id: number | null;
  suggestion_reason: MsgText;
  rule_types: string[];
  rule_trace?: RuleTrace[];
  track_count: number;
  track_names: Record<string, string>;
  tracks: TrackDiff[];
  warnings: PlanWarning[];
}

export interface PipelinePreview {
  token: string;
  albums: AlbumDiff[];
  changed_tracks: number;
  warning_count: number;
  /** warnings that need a decision or block (notes excluded) */
  decision_count: number;
}

export interface PipelineRequest {
  album_ids?: number[];
  track_ids?: number[];
  /** album id -> provider id (null = none): the choice made in the dialog */
  providers?: Record<number, number | null>;
}

export interface TemplatePreview {
  ok: boolean;
  error: { message: MsgText; position: number } | null;
  items: { track_id: number; rel_path: string; path: string; segments: string[]; empty_vars: string[] }[];
  warnings: MsgText[];
}

// ---- grid edits

export interface TagOp {
  op: "set" | "remove" | "rename";
  key: string;
  values?: string[];
  new_key?: string;
}

export interface PictureOpItem {
  action: PictureAction;
  hash?: string;
  pic_type?: number;
}

export interface EditItem {
  expected_tags?: Tags;
  track_id: number;
  ops: TagOp[];
  /** optional picture op applied in the SAME changeset as the tag ops */
  pictures?: PictureOpItem;
}

export type BulkAction =
  | "set_value"
  | "find_replace"
  | "case"
  | "rename_tag"
  | "renumber"
  | "from_filename"
  | "totals";

export interface BulkPreview {
  provider_rule?: { type: "tag_replace"; params: Record<string, unknown> };
  changed_tracks: number;
  changed_values: number;
  matches: number;
  items: { track_id: number; name: string; changes: { key: string; old: string[]; new: string[] }[] }[];
  warnings: MsgText[];
}

export interface TimelineEntry {
  seq: number;
  label: MsgText;
  created_at: string;
  revision: string;
}

export interface EditTimelineState {
  workspace_id: number;
  cursor: number;
  head_revision: string | null;
  items: TimelineEntry[];
}

interface TrackPlacement {
  album_id: number;
  name: string | null;
  position: number;
}

export interface TimelineTrackDiff {
  track_id: number;
  rel_path: string;
  tags: TagDiffEntry[];
  pictures: TrackDiff["pictures"];
  album: { before: TrackPlacement; after: TrackPlacement } | null;
}

export interface HistoryResult {
  changeset: { seq: number; label: MsgText; revision: string } | null;
  workspace: WorkspaceInfo;
  album_id?: number;
  changed_tracks?: number;
}

export type AlbumGroupingMode = "folder" | "tags";

export interface AlbumGroupingPreview {
  mode: AlbumGroupingMode;
  token: string;
  before: number;
  after: number;
  changed: boolean;
  folders: { path: string; groups: { name: string | null; artist: string | null; tracks: string[] }[] }[];
  warnings: { path: string; message: MsgText }[];
}

export interface UploadedPicture {
  hash: string;
  mime: string;
  width: number;
  height: number;
  size: number;
}

export interface PreparedCover {
  width: number;
  height: number;
  bytes: number;
  format: string;
  sha256: string;
}

export interface CoverCandidate {
  candidate_id: string;
  reference_match?: boolean;
  id: string;
  provider: "caa" | "fanart" | "itunes";
  store_url?: string;
  scope: "release" | "release-group";
  title: string;
  artist: string;
  year: string | null;
  tracks: number | null;
  thumb_url: string;
  full_url: string;
  /** largest size the provider offers; `exact` = the real size, otherwise only an upper bound (null = unknown) */
  width: number | null;
  height: number | null;
  exact: boolean;
  tracks_mismatch: boolean;
  /** the artist does not match the album's: listed apart, under "Other results" */
  unrelated: boolean;
}

/** Real size of a candidate, measured by the server from the start of the image (`POST /api/cover-search/probe`). */
export type CoverProbe = { full_url: string } & (
  | { width: number; height: number; bytes: number | null; format: string; error?: undefined }
  | { error: MsgText }
);

/** International titles lookup (backend api/intl_routes.py, DESIGN 18.10). */
export type IntlPreference = "automatic" | "prefer_official" | "prefer_transliteration";
export type ReleaseSource = "discogs" | "musicbrainz" | "itunes";

export interface LinguisticEvidence {
  market?: string;
  language?: string;
  script?: string;
  status?: string;
  track_ref?: string;
  track_date?: string;
  collection_date?: string;
  subject?: string;
}

export interface IntlCandidate extends LinguisticEvidence {
  proposal_id?: string;
  style_only?: boolean;
  /** Conservative subset eligible for explicit edition spelling. */
  edition_style?: boolean;
  value: string;
  source: ReleaseSource;
  release?: string;
  kind: "official" | "pseudo_release" | "translation" | "alias" | "transliteration" | "sort_name";
  /** From a MusicBrainz Latin-script tracklist in the original language. */
  romanized?: boolean;
  confidence: "full" | "low";
  detail: MsgText;
  note?: MsgText;
  /** it comes from the release the user picked */
  chosen?: boolean;
}
export interface IntlField {
  ambiguous?: boolean;
  tag: "ARTIST" | "ALBUMARTIST" | "ALBUM" | "TITLE";
  intl_tag: string;
  track_ids: number[];
  current: string;
  /** the international value already stored (`*_INTL`) */
  existing: string | null;
  candidates: IntlCandidate[];
  /** index into `candidates` of the full-confidence suggestion */
  recommended: number | null;
}
export interface IntlRelease {
  reasons?: string[];
  aligned_tracks?: number;
  verified_tracks?: number;
  source: ReleaseSource;
  id: string;
  title: string;
  artist: string;
  date: string;
  tracks: number | null;
  confidence: "full" | "low";
  detail: MsgText;
  /** what tells two editions of the same title apart (null when the source does not say) */
  country: string | null;
  store?: string;
  formats: { name: string; qty: number }[];
  label: string | null;
  catno: string | null;
  barcode: string | null;
  discogs_id: string | null;
  /** what this release gives for the album: tracks is null while its tracklist has not been read */
  provides: { album: boolean; artist: boolean; tracks: number | null; tracks_total: number } | null;
  /** false when the album has no DATE tag: the release date is not checked */
  date_checked: boolean;
  date_matches: boolean;
  /** duration comparison once all tracks have been matched by disc and track number */
  tracklist_matches?: boolean;
}
export interface IntlArtistCredit {
  ambiguous?: boolean;
  suggestions?: Record<string, IntlCandidate[]>;
  tag: "ARTIST" | "ALBUMARTIST";
  original: string;
  track_ids: number[];
  /** Alternating name fragments and possible separators, exactly as written. */
  parts: string[];
  separators: number[];
  international: string[];
}
export interface ReviewContext {
  review_revision?: string;
  saved_release?: string | null;
  unavailable_release?: string | null;
  observed_tracks?: number;
  declared_tracks?: number | null;
}

export interface ReviewCommit {
  credit_edits?: CreditEdit[];
  revision: string;
  release?: string | null;
  save_identity: boolean;
  edits: OnlineFillEdit[];
  intl_edits: (IntlEdit | IntlCreditEdit)[];
  cover?: Pick<CoverCandidate, "candidate_id" | "provider"> & { sha256: string };
}

export interface IntlTitles extends ReviewContext {
  release_candidates: IntlRelease[];
  chosen: string | null;
  fields: IntlField[];
  artist_credits?: IntlArtistCredit[];
  errors: { source: string; error: MsgText }[];
  sources: { discogs: "ok" | "not_configured"; itunes?: "ok" };
}
/** Online fill of missing tags (backend api/online_fill_routes.py, DESIGN 18.19). */
export interface EditionEvidence {
  alignment?: { local_id: number; remote_index: number | null; reason: string; verified: boolean }[];
  release: string;
  facts: Partial<Record<"BARCODE" | "LABEL" | "PUBLISHER" | "CATALOGNUMBER", string>>;
  tracks: { disc: number | null; number: number | null; duration: number | null; title: string }[];
  error: MsgText | null;
}

export interface OnlineFillField {
  credits?: import("./artistCredits").AlbumCredit[];
  name_class?: "style" | "missing" | "review" | "warning";
  alignment?: string;
  proposal_id?: string;
  reasons?: string[];
  tag: string;
  value: string;
  source: ReleaseSource;
  /** the release the value comes from (`source:id`) */
  release: string;
  /** edition: needs a confirmed release; group: release group; hint: never pre-ticked (GENRE) */
  level: "edition" | "group" | "hint";
  ticked: boolean;
  /** the tracks that lack the tag */
  track_ids: number[];
  scope: "album" | "tracks";
  /** the values other tracks already have */
  current: string[];
  expected?: Record<number, string[]>;
}
/** A present value that probably disagrees with the confirmed release (validate mode): a warning, never ticked. */
export interface OnlineFillDiff extends OnlineFillField {
  severity: "info" | "warn";
  reason: "year_differs" | "value_differs" | "count_differs";
}
export interface OnlineFill extends ReviewContext {
  edition_markets?: GeneralSettings["edition_markets"];
  release_candidates: IntlRelease[];
  chosen: string | null;
  /** the match is full confidence or the user's pick: edition fields are offered */
  confirmed: boolean;
  by_barcode: boolean;
  barcode: string | null;
  fields: OnlineFillField[];
  /** only in validate mode (`?mode=validate`); empty otherwise */
  differs: OnlineFillDiff[];
  errors: { source: string; error: MsgText }[];
  sources: { discogs: "ok" | "not_configured" };
  /** the names of the sources asked */
  asked: string[];
}
export interface OnlineFillEdit {
  proposal_id?: string;
  release?: string;
  tag: string;
  value: string;
  track_ids: number[];
  source?: string;
  /** a «looks different» row: replace the value that is there */
  replace?: boolean;
  expected?: Record<number, string[]>;
}
/** Bulk online fill (backend api/online_fill_job_routes.py, DESIGN 18.20). */
export interface BulkFillItem extends ReviewContext {
  album_id: number;
  album: string;
  artist: string;
  status: "matched" | "needs_look";
  reason: "no_match" | "low_confidence" | "source_error" | "no_fields" | null;
  release: IntlRelease | null;
  by_barcode: boolean;
  fields: OnlineFillField[];
  errors: { source: string; error: MsgText }[];
}
export interface BulkFillState {
  generation?: number;
  state: "idle" | "running" | "done" | "cancelled" | "error";
  running: boolean;
  done: number;
  total: number;
  current: string;
  tags: string[];
  error: MsgText | null;
  summary: { matched: number; needs_look: number; proposals: number };
  items: BulkFillItem[];
}
export interface BulkFillEdit extends OnlineFillEdit {
  review_revision?: string;
  album_id: number;
}
export interface IntlEdit {
  evidence?: LinguisticEvidence & { kind?: string; release?: string };
  tag: string;
  track_ids: number[];
  value: string;
  original?: string;
  source?: string;
}

export interface IntlCreditEdit {
  tag: IntlArtistCredit["tag"];
  track_ids: number[];
  original: string;
  value: string[];
  credit_separators: number[];
}

export interface IntlExportPreviewRequest {
  tag: IntlField["tag"];
  track_ids: number[];
  edits: (IntlEdit | IntlCreditEdit)[];
}

export interface IntlExportProjection {
  destinations: {
    profile_id: number;
    profile: string;
    format: Destination;
    label: MsgText;
    enabled: boolean;
    outputs: { track_ids: number[]; tags: Tags; effects?: Record<string, string>; loss_codes?: ("fallback_original" | "merged_id3" | "work_title" | "ambiguous_credit")[]; error: MsgText | null }[];
  }[];
}

type ProjectionDestination = IntlExportProjection["destinations"][number];
export type HintDestination = Omit<ProjectionDestination, "outputs"> & {
  outputs: Omit<ProjectionDestination["outputs"][number], "tags">[];
};

export interface CoverSearchResult extends ReviewContext {
  candidates: CoverCandidate[];
  errors: { provider: CoverCandidate["provider"] | "musicbrainz"; error: MsgText }[];
  query: string;
  current: UploadedPicture | null;
  album_tracks: number;
}

export interface FolderImage {
  path: string;
  name: string;
  folder: string;
  size: number;
  width: number;
  height: number;
  preferred: boolean;
}

export type PictureAction = "set_front" | "add" | "remove" | "remove_front" | "remove_all";

// ---- export

export interface EncoderProfile {
  id: number;
  name: string;
  mode: "vbr" | "cbr" | "abr";
  vbr_quality: number;
  min_bitrate: number;
  max_bitrate: number;
  bitrate: number;
  crc: boolean;
  id3_version: "2.3" | "2.4";
  id3v1: boolean;
}
export type EncoderProfileInput = Omit<EncoderProfile, "id">;

export type IntlTitleMode =
  | "off" | "keep" | "off_both"
  | "intl" | "intl_keep" | "intl_both"
  | "compose" | "compose_keep" | "compose_both";

export type ArtistMode = "credit_list" | "credit_only" | "primary_list" | "keep";
export interface ArtistOutput {
  artist_mode: ArtistMode;
  artist_separator: string;
  id3_version: "2.3" | "2.4" | null;
}

export interface UsbTarget {
  max_px: number;
  max_kib: number;
  path_bytes: number;
  depth: number;
}
export interface FolderCover {
  mode: "source" | "max";
  max_px: number;
  jpeg_quality: number;
}
export interface ProjectedImage {
  width: number;
  height: number;
  bytes: number;
  sha256: string;
}
export interface UsbPreview {
  images: ProjectedImage[];
  verify: boolean;
}

export interface DestinationConfig {
  edition_folders?: "off" | "compact" | "raw";
  edition_provider?: boolean;
  edition_mastering?: boolean;
  edition_country?: boolean;
  edition_catalog?: boolean;
  edition_omit_standard?: boolean;
  usb?: UsbTarget | null;
  folder_cover?: FolderCover | null;
  compose_work_title?: boolean;
  artist_mode?: ArtistMode;
  artist_separator?: string;
  enabled: boolean;
  /** absolute container path inside an allowed export root */
  base_path: string;
  template: string;
  cover_mode: "source" | "max";
  cover_max_px: number;
  jpeg_quality: number;
  cover_jpg: boolean;
  replaygain: "off" | "track" | "album";
  verify: boolean;
  /** write <album>.m3u8 in each album folder */
  playlist: boolean;
  /** write <track>.lrc next to every track that has synced lyrics (default on) */
  lrc?: boolean;
  /** How to write international titles to the output file. Defaults to "compose". */
  intl_titles?: IntlTitleMode;
}
export const EXTRA_EXTENSIONS = ["pdf", "cue", "log", "txt", "jpg", "png"] as const;
export type ExtraExtension = (typeof EXTRA_EXTENSIONS)[number];
export interface FlacConfig extends DestinationConfig {
  /** copy files such as booklets next to the album */
  extra_files: boolean;
  extra_exts: ExtraExtension[];
  /** write flacflow.json (provenance) in each album folder */
  manifest: boolean;
  /** source without STREAMINFO MD5: re-encode losslessly so the file gets one */
  fill_md5: boolean;
  /** checksum file per album folder (DESIGN 17.9) */
  checksums: ChecksumMode;
}
export type ChecksumMode = "none" | "ffp" | "md5" | "both";
export interface Mp3Config extends DestinationConfig {
  encoder_profile_id: number | null;
}
/** Third destination for phones: Opus, AAC or lossless ALAC (the encoder settings live here). */
export interface OpusConfig extends DestinationConfig {
  codec: "opus" | "aac" | "alac";
  /** Opus: VBR or CBR; AAC: CBR (default) or VBR; ignored for ALAC */
  mode: "vbr" | "cbr";
  bitrate: number;
  /** native ffmpeg aac -q:a, AAC VBR only */
  aac_quality: number;
  /** ALAC only: cap the sample rate at 44.1 / 48 kHz (by family) */
  limit_rate: boolean;
  /** ALAC only: cap the bit depth at 16 bit (dither) */
  limit_depth: boolean;
}
/** Fourth destination: FLAC with a sample rate and bit depth ceiling (DESIGN 14.8). */
export interface FlacLiteConfig extends DestinationConfig {
  /** cap the sample rate at 44.1 / 48 kHz (by family) */
  limit_rate: boolean;
  /** cap the bit depth at 16 bit (dither) */
  limit_depth: boolean;
  /** 0-8; only for re-encoded files */
  compression: number;
  /** passthrough files without STREAMINFO MD5: as in the FLAC destination */
  fill_md5: boolean;
  /** checksum file per album folder (DESIGN 17.9) */
  checksums: ChecksumMode;
}
export const OPUS_DEFAULT_BITRATE = 160;
export const AAC_DEFAULT_BITRATE = 256;
export interface ExportProfile {
  id: number;
  name: string;
  position: number;
  flac: FlacConfig;
  mp3: Mp3Config;
  opus: OpusConfig;
  flac_lite: FlacLiteConfig;
}
export type ExportProfileInput = { name: string; flac: FlacConfig; mp3: Mp3Config; opus: OpusConfig; flac_lite: FlacLiteConfig };

/** The create endpoint fills omitted destination settings with its defaults. */
export type ExportProfileCreate = { name: string } & {
  [D in Destination]: Partial<ExportProfileInput[D]> & { enabled: boolean };
};

export interface ExportSettings {
  dots_only: string;
  strip_trailing_dots: boolean;
  collapse_spaces: boolean;
  replacements: Record<string, string>;
  default_replacements: Record<string, string>;
  source_name: string;
  roots: ExportRoot[];
  default_bases: Record<Destination, string>;
  cover_presets: number[];
  lame_bitrates: number[];
}

export type Destination = "flac" | "mp3" | "opus" | "flac_lite";
export const DESTINATIONS: Destination[] = ["flac", "mp3", "opus", "flac_lite"];
/** Label of a destination: the third one is the phone, with the codec as a suffix ("Telefono (ALAC)"), from the
 * plan's labels or the profile's codec. */
export function destLabel(d: Destination, labels?: Partial<Record<Destination, MsgText>>, cfg?: { codec?: string }): string {
  if (d === "flac_lite") return translate("dest.flacLite");
  if (labels?.[d]) return msgText(labels[d]);
  if (d === "opus") {
    const codec = cfg?.codec === "aac" ? "AAC" : cfg?.codec === "alac" ? "ALAC" : cfg?.codec === "opus" ? "Opus" : null;
    return codec ? translate("dest.phone", { codec }) : translate("dest.phoneAny");
  }
  return d.toUpperCase();
}

export interface ExportRoot {
  path: string;
  exists: boolean;
  writable: boolean;
  error: MsgText | null;
  /** usable, but the root itself is read-only: only the volumes mounted inside it are writable */
  warning?: MsgText | null;
}
/** GET /api/config: the roots carry an error when they are ignored (DESIGN 12.6, 14.13). */
export interface AppConfig {
  local: boolean;
  version: string;
  source_path: string;
  source_exists: boolean;
  export_roots: ExportRoot[];
  archive_roots: ExportRoot[];
  reference_roots: ExportRoot[];
  /** environment-only values, read-only in Settings › System › Info */
  staging: string;
  lrclib_url: string;
  allowed_hosts: string[];
}
export interface FolderEntry {
  name: string;
  path: string;
  blocked: MsgText | null;
  is_root: boolean;
}
export interface FolderListing {
  path: string;
  parent: string | null;
  is_root: boolean;
  blocked?: MsgText | null;
  entries: FolderEntry[];
}

export interface PlanItem {
  disc_number?: string;
  track_number?: string;
  usb?: UsbPreview;
  track_id: number;
  album_id: number;
  destination: Destination;
  src_rel: string;
  path: string;
  errors: MsgText[];
  warnings: MsgText[];
  exists: boolean;
  integrity: IntegrityStatus;
  forced: boolean;
  /** a lossy source copied as it is (DESIGN 18.15) */
  lossy: boolean;
  duration: number;
  channels: number;
  audition_encoded: boolean;
}
export interface PlanLossyAlbum {
  kind: SourceKind;
  summary: string;
  exported: Destination[];
  skipped: Destination[];
}
export interface PlanCover {
  artwork?: ProjectedImage;
  album_id: number;
  destination: Destination;
  path: string;
  errors: MsgText[];
  exists: boolean;
  /** written once, by the other destination (same folder) */
  shared: boolean;
}
export interface PlanExtra {
  album_id: number;
  destination: Destination;
  src_rel: string;
  size: number;
  path: string;
  errors: MsgText[];
  exists: boolean;
}
export interface PlanManifest {
  album_id: number;
  destination: Destination;
  path: string;
  errors: MsgText[];
  exists: boolean;
}
export interface PlanPlaylist {
  album_id: number;
  destination: Destination;
  path: string;
  errors: MsgText[];
  exists: boolean;
}
export interface PlanLrc {
  track_id: number;
  album_id: number;
  destination: Destination;
  path: string;
  errors: MsgText[];
  exists: boolean;
}
export interface PlanChecksum {
  album_id: number;
  destination: Destination;
  path: string;
  fmt: "ffp" | "md5";
  errors: MsgText[];
  exists: boolean;
}
export interface PlanSplit {
  album_id: number;
  album_name: string;
  destination: Destination;
  folders: { folder: string; count: number; main: boolean }[];
  culprits: { track_id: number; src_rel: string; title: string; folder: string }[];
  fixable: boolean;
  hint: MsgText;
}
export interface OutputBytes {
  exact_bytes: number;
  estimated_bytes: number;
  estimated_files: number;
  unknown_files: number;
}
export interface ScrobbleCheck {
  missing: ("ARTIST" | "TITLE")[];
  composed: ("ARTIST" | "TITLE")[];
}

export interface ExportPlan {
  space?: Partial<Record<Destination, { free_bytes: number | null; skip: OutputBytes; overwrite: OutputBytes }>>;
  token: string;
  profile_id: number;
  profile_name: string;
  destinations: Destination[];
  /** effective base path per destination */
  bases: Partial<Record<Destination, string>>;
  album_ids: number[];
  albums: Record<string, string>;
  album_folder_suffixes: Record<number, string>;
  edition_folders: Record<number, Partial<Record<Destination, string[]>>>;
  errors: MsgText[];
  warnings: MsgText[];
  /** tier of each warning, same order */
  warning_tiers: Tier[];
  /** counts of the header: blocks / decisions (split albums, the conflicts block, other decisions) / notes */
  tiers: { block: number; decision: number; note: number };
  /** informational lines (never stop automatic mode) */
  notes: MsgText[];
  splits: PlanSplit[];
  error_count: number;
  recovery_bytes?: number;
  recovery_days?: number;
  existing_count: number;
  item_count: number;
  items: PlanItem[];
  covers: PlanCover[];
  extras: PlanExtra[];
  manifests: PlanManifest[];
  playlists: PlanPlaylist[];
  checksums: PlanChecksum[];
  lrcs?: PlanLrc[];
  /** FLAC / MP3 / Opus / AAC / ALAC per destination */
  labels: Partial<Record<Destination, MsgText>>;
  /** albums with lossy files: where they go and where they are skipped (no re-encoding); by album id */
  lossy_albums: Record<string, PlanLossyAlbum>;
  /** what the destination check found for these albums (DESIGN 14.3); only warnings */
  destination_check: PlanDestCheck;
  ok: boolean;
}

export type ItemStatus =
  | "pending"
  | "running"
  | "written"
  | "verified"
  | "verify_failed"
  | "skipped"
  | "error"
  | "cancelled";
export interface RunAlbum {
  album_id: number | null;
  name: string;
  total: number;
  done: number;
  written: number;
  verified: number;
  verify_failed: number;
  skipped: number;
  error: number;
  cancelled: number;
}
export interface RunItem {
  id: number;
  album_id: number | null;
  album_name: string;
  track_id: number | null;
  kind: "track" | "cover" | "extra" | "manifest" | "playlist" | "checksum" | "lrc";
  destination: Destination;
  src_rel: string;
  path: string;
  status: ItemStatus;
  message: MsgText | null;
  forced: boolean;
  verify_enabled: boolean;
}
export interface RunTotals {
  total: number;
  done: number;
  pending: number;
  running: number;
  written: number;
  verified: number;
  verify_failed: number;
  skipped: number;
  error: number;
  cancelled: number;
}
export interface ArchivedItem {
  archive_only?: boolean;
  from: string;
  to: string;
  kind: "folder" | "file" | "zip";
  files: number;
  renamed: boolean;
  /** files of this move that were renamed with a "(2)" suffix, replaced, or left in the source */
  renamed_files?: number;
  overwritten?: number;
  skipped?: number;
}
/** Where an album's originals go: the default archive folder, or the folder of an archive rule (DESIGN 18.6). */
export type ArchiveKeepFrom = "source_root" | "rule_folder" | "artist" | "album";
export type ConflictPolicy = "skip" | "overwrite" | "keep_both";
export interface ArchiveRule {
  /** folder relative to the source root */
  source: string;
  /** folder inside the archive roots */
  destination: string;
  keep_from: ArchiveKeepFrom;
  /** a stored rule that no longer validates (the environment changed) */
  error?: MsgText;
}
export interface CleanupReport {
  mode: "keep" | "archive" | "delete";
  copy_only?: boolean;
  deleted: string[];
  /** archive mode: what was moved, from the source to the archive */
  moved?: ArchivedItem[];
  copied?: ArchivedItem[];
  failed?: { from: string; reason: MsgText }[];
  archive_dir?: string;
  archive_dirs?: string[];
  policy?: ConflictPolicy;
  /** groups archived with "Do not move": removed from the workspace, source files untouched */
  not_moved?: string[];
  skipped?: { from: string; to: string; reason: MsgText }[];
  overwritten?: { from: string; to: string }[];
  skipped_count?: number;
  overwritten_count?: number;
  renamed_count?: number;
  left: string[];
  errors: MsgText[];
  albums: number;
  tracks: number;
  workspace_closed?: boolean;
}
export interface ReplayGainAlbum {
  album_id: number;
  name: string;
  mode: "track" | "album";
  tracks: number;
  track_gain_min: number | null;
  track_gain_max: number | null;
  album_gain: number | null;
  album_peak: number | null;
  warnings: MsgText[];
}
export interface ReplayGainReport {
  albums: ReplayGainAlbum[];
  warnings: MsgText[];
}
export interface ExportRun {
  id: number;
  status: "running" | "done" | "cancelled" | "error" | "interrupted";
  error: MsgText | null;
  profile_name: string;
  destinations: Destination[];
  /** FLAC / MP3 / Opus / AAC per destination */
  labels?: Partial<Record<Destination, MsgText>>;
  policy: string;
  created_at: string;
  finished_at: string | null;
  cleanup: CleanupReport | null;
  can_retry_failed: boolean;
  replaygain: ReplayGainReport | null;
  rg_progress?: { done: number; total: number; active: boolean } | null;
  totals: RunTotals;
  by_destination: Record<string, Record<string, number>>;
  /** counters per kind of file: track | cover | extra | manifest */
  by_kind?: Record<string, Record<string, number>>;
  albums: RunAlbum[];
  current: { destination: Destination; path: string; stage?: "write" | "verify" }[];
  eta_seconds: number | null;
  errors?: RunItem[];
  forced?: RunItem[];
  /** scans asked to the media servers after the run (DESIGN 14.9); null until they finish */
  media_servers?: MediaScanReport | null;
  /** scripts run after the run (DESIGN 17.10); null when there were none or until they finish */
  hooks?: HookReport | null;
  /** tracks whose missing STREAMINFO MD5 was computed by a lossless re-encode */
  md5_filled?: number;
}
export interface HookOutcome {
  script: string;
  status: "ok" | "failed" | "timeout" | "refused" | "missing" | "error";
  exit_code: number | null;
  duration: number;
  output: string;
  truncated: boolean;
  message: MsgText | null;
}
export interface HookReport {
  at: string;
  hooks: HookOutcome[];
}
export interface HookSetting {
  script: string;
  enabled: boolean;
  destinations: Destination[];
  timeout: number;
  automatic: boolean;
  /** the script is still in the hooks folder */
  available?: boolean;
}
export type HookSettingInput = Omit<HookSetting, "available">;
export interface HooksView {
  dir: string;
  scripts: string[];
  hooks: HookSetting[];
  destinations: Destination[];
  default_timeout: number;
  max_timeout: number;
  /** FlacFlow runs as root: hooks will not run */
  refused: boolean;
}
export interface MediaScanReport {
  at: string;
  servers: { id: number; name: string; kind: MediaServerKind; ok: boolean; message: MsgText; folders: number }[];
}
export interface ArchiveMovePreview {
  from: string;
  /** null: this group is not moved */
  to: string | null;
  kind: "folder" | "file" | "zip";
  /** names ("Artist — Title") of the albums it holds, its audio files and the files that exist already at the destination */
  albums?: string[];
  files?: number;
  conflicts?: number;
  archive_only?: boolean;
}
/** The destination repeats the first folder kept below it (".../Qobuz" + "Qobuz/Artist/Album"). */
export interface ArchiveWarning {
  kind: "duplicate_segment";
  destination_segment: string;
  kept_segment: string;
}
/** The albums that one archive rule (or the default) applies to, with what this run will do with them. */
export interface ArchiveGroup {
  /** "default" or "rule:<source>" */
  id: string;
  rule: ArchiveRule | null;
  destination: string;
  default_destination: string;
  keep_from: ArchiveKeepFrom;
  default_keep_from: ArchiveKeepFrom;
  do_not_move: boolean;
  error: MsgText;
  albums: string[];
  moves: ArchiveMovePreview[];
  example: ArchiveMovePreview | null;
  conflict_count: number;
  file_count?: number;
  warning?: ArchiveWarning | null;
}
export interface ArchiveConflict {
  group: string;
  from: string;
  to: string;
  kind: "file" | "type";
}
/** The choices of one group that differ from the rule's, sent back to the preview and the run. */
export interface ArchiveGroupChoice {
  id: string;
  destination?: string | null;
  keep_from?: ArchiveKeepFrom;
  do_not_move?: boolean;
}
export interface ArchivePreview {
  unverified: CleanupPreview["unverified"];
  copy_only: boolean;
  groups: ArchiveGroup[];
  conflicts: ArchiveConflict[];
  conflict_count: number;
  /** identifies this exact plan: the run refuses to go on if the files or settings changed since */
  token: string;
  roots_configured: boolean;
  configured: boolean;
  archive_dir: string;
  error: MsgText | null;
  allowed: boolean;
  album_ids: number[];
  archive_only_candidates: (CleanupAlbum & { group_id: string })[];
  track_count: number;
  file_count: number;
  moves: { from: string; to: string; kind: "folder" | "file" | "zip" }[];
  zip: ZipCleanup | null;
  left: string[];
  extra_files: string[];
  extra_files_more: number;
}
/** A ZIP workspace is cleaned up as one indivisible unit: the ZIP itself (DESIGN 13.2). */
export interface ZipCleanup {
  rel: string;
  name: string;
  size: number;
  inner_files: number;
  albums: number;
  eligible: number;
  /** why archive/delete are not possible (null = possible) */
  reason: MsgText | null;
}
export type CleanupAlbumStatus = "running" | "done" | "skipped" | "failed";
/** The cleanup job (a background job: progress while it runs, the report when it is over). */
export interface CleanupJobState {
  running: boolean;
  run_id: number | null;
  mode: "keep" | "archive" | "delete" | null;
  copy_only?: boolean;
  /** idle | preparing | verifying | processing | moving | copying | deleting | pruning | finalizing | done | error */
  phase: string;
  current: string;
  albums_total: number;
  albums_done: number;
  files_total: number;
  files_done: number;
  /** album id -> status; an album that is not listed is waiting */
  album_status: Record<string, CleanupAlbumStatus>;
  report?: CleanupReport | null;
  error?: MsgText | null;
}
/** An album a cleanup can take: where it lies in the source (relative to the source root) and how many files it has. */
export interface CleanupAlbum {
  album_id: number;
  name: string;
  folder: string;
  files: number;
}
export interface CleanupPreview {
  delete_token: string;
  zip: ZipCleanup | null;
  albums: CleanupAlbum[];
  archive: ArchivePreview;
  album_ids: number[];
  /** exported albums with already-present (unverifiable) files: keep only, unless opted in */
  unverified: { album_id: number; name: string; reason: MsgText; files: string[] }[];
  /** albums "keep" forgets (everything exported, even modified/unverified ones) */
  keep_album_count: number;
  keep_album_ids: number[];
  unexported_album_ids: number[];
  /** albums with forced tracks (corrupt sources exported on request): keep only */
  forced_albums: { album_id: number; name: string; reason: MsgText }[];
  delete_allowed: boolean;
  mixed?: boolean;
  cue?: boolean;
  has_flac: boolean;
  uncopied_extras: string[];
  uncopied_count: number;
  extra_files: string[];
  extra_files_more: number;
  blocked: {
    album_id: number;
    name: string;
    reason: MsgText;
    files?: string[];
    kind: "failed" | "modified" | "output_unavailable";
    export_verified?: boolean;
    metadata_losses?: { path: string; tags: Record<string, number>; pictures: Record<string, number> }[];
  }[];
  whole_folders: string[];
  files: string[];
  left: string[];
  file_count: number;
  track_count: number;
  errors: MsgText[];
}

export interface BackupInfo {
  name: string;
  /** local time, ISO */
  created: string;
  size: number;
  files: { db?: number; json?: number };
}

export interface BackupView {
  backup_enabled: boolean;
  backup_time: string;
  backup_keep: number;
  backup_include_secrets: boolean;
  backups: BackupInfo[];
  last: { ok: boolean; at: string; trigger: string; error?: MsgText } | null;
  running: boolean;
  next_run: string | null;
  directory: string;
}

export type DatePrecision = "year" | "full" | "keep";
export interface TagCoverageRow {
  tag: string;
  level: "required" | "recommended";
  /** the online fill can look this tag up */
  fillable: boolean;
  complete: number;
  partial: number;
  missing: number;
  album_ids_partial: number[];
  album_ids_missing: number[];
}

export interface TagCoverage {
  albums_total: number;
  tags: TagCoverageRow[];
}

export interface TagSchema {
  required: string[];
  recommended: string[];
  /** tags the whitelist preserves when present, with no note when missing */
  keep: string[];
  /** the album-wide tags, in order: the album fields of the Edit panel and the tags compared across tracks (DESIGN 18.12) */
  album: string[];
}

export interface GeneralSettings {
  disc_regex: string;
  default_disc_regex: string;
  cover_names: string[];
  default_cover_names: string[];
  auto_analyze: boolean;
  itunes_metadata: boolean;
  itunes_covers: boolean;
  accuraterip_enabled: boolean;
  /** DSD to PCM rate (DESIGN 17.2): auto = 88.2 kHz for DSD64, 176.4 kHz above */
  dsd_rate: "auto" | "88.2" | "176.4";
  /** warn when the front cover is smaller than this side in px; 0 = no check (DESIGN 17.7) */
  review_retention_minutes: number;
  max_encoders: number;
  active_encoders: number;
  encoders_managed: boolean;
  audio_cpus: number;
  cover_min_side: number;
  last_cover_min_side: number | null;
  default_cover_min_side: number;
  /** the album-level tags of the Edit panel, in order (DESIGN 18.12): a view of `tag_schema.album` */
  album_fields: string[];
  default_album_fields: string[];
  /** DATE precision (DESIGN 18.17): year only (YYYY), full date (YYYY-MM-DD, year when unknown) or kept as is */
  date_precision: DatePrecision;
  default_date_precision: DatePrecision;
  /** the tag schema (DESIGN 18.16): required, recommended and Keep tags, plus the ordered album fields */
  tag_schema: TagSchema;
  default_tag_schema: TagSchema;
  keep_groups?: Record<"publication" | "recording" | "stores" | "artistic" | "technical" | "rights" | "description", string[]>;
  /** tags FlacFlow's tools write: the whitelist never removes them */
  managed_tags: string[];
  /** international titles format (DESIGN 18.10), with {original} and {international} */
  intl_format: string;
  intl_import_mode: IntlImportMode;
  default_intl_format: string;
  edition_markets: Partial<Record<ReleaseSource | "global", string[]>> & { strict?: boolean };
  edition_countries: Record<string, string>;
  edition_suffixes: string[];
  edition_duration_percent: number;
  intl_preference: IntlPreference;
  /** Discogs token: never the value, only where it comes from */
  fanart_api_key: "env" | "setting" | "none";
  discogs_token: "env" | "setting" | "none";
  /** minutes between checks for new purchases (0 = off) */
  purchases_interval_min: number;
  last_purchases_interval_min: number | null;
  default_purchases_interval_min: number;
  /** days the export history is kept (0 = unlimited) */
  history_retention_days: number;
  default_history_retention_days: number;
  /** provider detection (DESIGN 14.10) */
  detect_threshold: number;
  detect_margin: number;
  default_detect_threshold: number;
  default_detect_margin: number;
  source_name: string;
  archive_dir: string;
  /** why the stored archive folder stopped being usable (environment changed) */
  archive_error: MsgText | null;
  archive_roots: ExportRoot[];
  /** where the originals of a folder of the source go (DESIGN 18.6); the archive folder is the default */
  archive_rules: ArchiveRule[];
}

export interface RegexTestResult {
  ok: boolean;
  error?: MsgText;
  results: { name: string; disc: number | null }[];
}

export type ImportMode = "replace" | "merge";
export interface NameDiff {
  added: string[];
  replaced: string[];
  removed: string[];
  rules?: number;
}
export interface ImportPreview {
  valid: boolean;
  errors: MsgText[];
  warnings?: MsgText[];
  mode?: ImportMode;
  albums_losing_provider?: number;
  sections?: {
    providers?: NameDiff;
    common?: { current: number; incoming: number; action: "kept" | "replaced" };
    encoder_profiles?: NameDiff;
    eq_presets?: NameDiff;
    export_profiles?: NameDiff;
    hooks?: NameDiff;
    notifications?: NameDiff;
    media_servers?: NameDiff;
    sanitize_replacements?: { changed: string[] };
    general?: { changes: { key: string; old: unknown; new: unknown }[] };
  };
}

export interface HistoryCounts {
  files: number;
  removed: number;
  present: number;
  /** Opus or AAC (third destination only) */
  label?: MsgText;
}
export interface FolderCheckIssue {
  kind: "decode" | "md5" | "tags" | "cover";
  level: "error" | "warning";
  message: MsgText;
}
export interface FolderCheckFile {
  path: string;
  format: "flac" | "mp3" | "opus" | "aac";
  status: "ok" | "warning" | "error";
  issues: FolderCheckIssue[];
}
export interface FolderCheckManifest {
  folder: string;
  manifest: {
    present: boolean;
    checked: number;
    ok: number;
    mismatched: { path: string; reason: MsgText }[];
    missing: string[];
    error: MsgText | null;
  };
}
export interface FolderCheckChecksum {
  folder: string;
  file: string;
  kind: "ffp" | "md5";
  checked: number;
  ok: number;
  mismatched: { path: string; reason: MsgText }[];
  missing: string[];
  ignored: number;
  error: MsgText | null;
}
export interface FolderCheckReport {
  consistency?: false;
  duplicates: string[][] | null;
  folder: string;
  started_at: string;
  finished_at: string;
  cancelled: boolean;
  error: MsgText | null;
  required_tags: string[];
  required_tags_source: "common" | "default";
  totals: { files: number; ok: number; warnings: number; errors: number; manifest_problems: number; checksum_problems: number; of: number };
  files: FolderCheckFile[];
  truncated: number;
  manifests: FolderCheckManifest[];
  checksums: FolderCheckChecksum[];
}
export interface PlayerCopyFolders {
  source: string;
  target: string;
}

export interface PlayerCopySelection {
  albums: string[];
  playlists: string[];
}

export interface PlayerCopyCatalog {
  albums: { path: string; tracks: number }[];
  playlists: string[];
}

export interface PlayerCopyRequest extends PlayerCopyFolders {
  selection?: PlayerCopySelection;
  update?: boolean;
}

export type PlayerCopyCategory = "missing" | "present" | "conflict" | "update";

export interface PlayerCopyPreview {
  token: string;
  counts: Record<PlayerCopyCategory, number>;
  samples: Record<PlayerCopyCategory, string[]>;
  bytes: number;
  free: number;
  required_bytes?: number;
  ignored_playlist_entries: number;
}

export interface PlayerCopyState {
  supported: boolean;
  phase: "idle" | "checking" | "copying" | "done" | "cancelled" | "error";
  target: string;
  done: number;
  total: number;
  bytes_copied: number;
  error: MsgText;
}

export const playerCopyRunning = (state?: PlayerCopyState) =>
  state?.phase === "checking" || state?.phase === "copying";

export interface FolderCheckState {
  consistency?: boolean;
  report_id?: string | null;
  running: boolean;
  done: number;
  total: number;
  counts: Partial<Record<"found" | "ok" | "warning" | "error" | "manifest_problems" | "checksum_problems", number>>;
  folder: string;
  has_report: boolean;
}
export type RestructureRoot = "flac" | "mp3" | "opus" | "flac_lite";
export interface TagChange {
  op: "add" | "remove" | "change";
  key: string;
  from: string | null;
  to: string | null;
}
/** One line of an album of the preview. Single-folder mode (custom template) only has plain moves (no kind). */
export interface RestructureFile {
  /** null: nothing to do for this entry (an up to date file), it cannot be selected */
  id: string | null;
  kind?: "move" | "tags" | "uptodate";
  root?: RestructureRoot;
  from?: string;
  to?: string;
  /** tags / uptodate: the file of the derived folder */
  path?: string;
  paired?: "path" | "tags";
  changes?: TagChange[];
  more?: number;
  total?: number;
  cover_changed?: boolean;
}
export interface RestructureRelated {
  from: string;
  to: string;
  kind: "image" | "extra" | "manifest" | "playlist" | "checksum";
  skip: MsgText;
  root?: RestructureRoot;
}
export interface RestructureAlbum {
  key: string;
  label: MsgText;
  files: RestructureFile[];
  related: RestructureRelated[];
}
export interface RestructurePreview {
  roots?: { name: RestructureRoot; path: string }[];
  token: string;
  mode?: "profile";
  root: string;
  template: string;
  profile?: string;
  update_tags?: boolean;
  apply_structure?: boolean;
  albums: RestructureAlbum[];
  /** single-folder mode: paths; profile mode: with the root they belong to */
  in_place: (string | { root: RestructureRoot; path: string })[];
  missing: { root?: RestructureRoot; path: string; reasons: MsgText[] }[];
  conflicts: { root?: RestructureRoot; path: string; to: string; reason: MsgText }[];
  unreadable: { root?: RestructureRoot; path: string; error: MsgText }[];
  unmatched?: { root: RestructureRoot; path: string; reason: MsgText }[];
  flacs_without?: { root: RestructureRoot; path: string }[];
  warnings: MsgText[];
  totals: {
    audio: number;
    movable: number;
    albums: number;
    in_place: number;
    missing: number;
    conflicts: number;
    unreadable: number;
    related: number;
    related_skipped: number;
    symlinks_skipped: number;
    pairs?: number;
    tags?: number;
    tags_uptodate?: number;
    unmatched?: number;
    flacs_without?: number;
  };
}
/** Body of the preview and run requests: the unified tool, or one folder with a typed template. */
export type RestructureRequest =
  | { path: string; template: string }
  | { profile_id: number; flac_path: string; derived: { destination: Exclude<RestructureRoot, "flac">; path: string }[]; update_tags: boolean; apply_structure: boolean };
export interface RestructureState {
  running: boolean;
  done: number;
  total: number;
  counts: Record<string, number>;
  folder: string;
  has_report: boolean;
  /** scan / pair / plan = the preview job (total 0 while the folder is being listed), tags / move = the run */
  phase: "scan" | "pair" | "plan" | "tags" | "move";
  has_preview: boolean;
  preview_error: MsgText | null;
  preview_cancelled: boolean;
}
export interface RestructureReport {
  folder: string;
  template: string;
  mode?: "profile";
  profile?: string;
  started_at: string;
  finished_at: string;
  cancelled: boolean;
  error: MsgText | null;
  totals: Record<string, number>;
  excluded: Record<string, number>;
  files: { from: string; to: string; kind: string; root?: RestructureRoot; status: "moved" | "written" | "failed" | "skipped" | "cancelled"; method: string | null; error: MsgText }[];
  removed_folders: string[];
}
export interface HistoryRunInfo {
  id: number;
  /** "restructure" = an Applica struttura run (information only) */
  kind?: "export" | "restructure";
  restructured?: number;
  finished_at: string | null;
  workspace_rel: string;
  profile_name: MsgText;
  destinations: Destination[];
  counts: Partial<Record<Destination, HistoryCounts>>;
  archived?: number;
  /** produced (or stopped) by the automatic mode (DESIGN 14.11); information only */
  automatic?: boolean;
  auto_outcome?: MsgText | null;
}
export interface ArchiveMoveInfo {
  id: number;
  moved_at: string | null;
  export_run_id: number | null;
  history_run_id: number | null;
  from: string;
  to: string;
  kind: "folder" | "file" | "zip";
  files: number;
  archive_only?: boolean;
  copy_only?: boolean;
}
export interface HistoryFileInfo {
  id: number;
  kind: "track" | "cover" | "extra" | "manifest" | "playlist" | "checksum" | "lrc";
  destination: Destination;
  /** FLAC / MP3 / Opus / AAC */
  label: MsgText;
  dest_path: string;
  size: number;
  sha256: string;
  src_rel: string;
  album_title: string;
  album_artist: string;
  status: "verified" | "written";
  removed_at: string | null;
  removed_reason: MsgText | null;
}

// ---------------------------------------------------------------- compare (Confronto, DESIGN 12.4-B)

export interface CompareTrackLabel {
  id: number;
  title: string;
  album: string;
  artist: string;
  disc: string;
  track: string;
}
export interface CompareRef {
  id: string;
  kind: "upload" | "export";
  name: string;
  display: string;
  format: "mp3" | "flac" | "opus" | "aac" | "alac";
  size: number;
  duration: number;
  info: { title: string; album: string; track: string; disc: string; artist: string };
  track_id: number | null;
  track: CompareTrackLabel | null;
  confidence: number;
  reason: MsgText;
  candidates: number[];
  included: boolean;
  manual: boolean;
  verdict: CompareVerdictKind | null;
}
export type CompareVerdictKind = "equivalent" | "metadata_differences" | "audio_differences" | "audio_better" | "error";
export type CompareAudioAxis = "better" | "same" | "different" | "error";
export interface CompareState {
  exists: boolean;
  status: "idle" | "running" | "done" | "cancelled" | "error";
  message?: MsgText;
  refs: CompareRef[];
  workspace_open?: boolean;
  profiles?: { id: number; name: string }[];
  profile_id?: number | null;
  profile_name?: string;
  progress?: { done: number; total: number; current: string | null; stage: MsgText };
  has_results?: boolean;
  expires_hours?: number;
}
export interface CompareBrowse {
  path: string;
  parent: string | null;
  is_root: boolean;
  entries: { name: string; path: string; dir: boolean; size: number }[];
}
export interface CompareWsTrack {
  id: number;
  title: string;
  album: string;
  artist: string;
  disc: string;
  track: string;
  duration: number;
}
export interface CmpFormatRow {
  key: string;
  label: MsgText;
  ref: string | number | boolean | Msg | null;
  ours: string | number | boolean | Msg | null;
  status: "equal" | "different";
  severity: "critical" | "info" | null;
  unit: MsgText;
}
export interface CmpTagRow {
  key: string;
  ref: string[] | null;
  ours: string[] | null;
  ref_encoding: string | null;
  ours_encoding: string | null;
  status: "equal" | "equivalent" | "different" | "only_ref" | "only_ours";
}
export interface CmpCoverSide {
  present: boolean;
  mime?: string;
  bytes?: number;
  type?: number;
  count?: number;
  sha256?: string;
  width?: number;
  height?: number;
}
export interface CmpSpectrum {
  freqs: number[];
  ref: (number | null)[] | null;
  ours: (number | null)[] | null;
  src: (number | null)[] | null;
}
export interface CmpLoud {
  lufs: number | null;
  true_peak_db: number | null;
}
export interface CompareItem {
  ref_id: string;
  name: string;
  display: string;
  kind: "mp3" | "flac" | "opus" | "aac" | "alac";
  size: number;
  match: { track: CompareTrackLabel | null; confidence: number; reason: MsgText; manual: boolean };
  error?: MsgText;
  /** audio and metadata are the two axes of the combined verdict, shown separately */
  verdict: { verdict: CompareVerdictKind; label: MsgText; audio: CompareAudioAxis; metadata: "same" | "different" | null; audio_causes: Msg[]; metadata_causes: Msg[] };
  [k: string]: any;
}
export interface CompareReport {
  generated_at: string;
  profile: { id: number; name: string };
  status: string;
  thresholds: Record<string, number>;
  summary: {
    tracks: number;
    counts: Record<CompareVerdictKind, number>;
    audio_counts: Record<CompareAudioAxis, number>;
    metadata_counts: Record<"same" | "different", number>;
    equivalent_pct: number;
    mean_delta_snr_db: number | null;
    worst_delta_snr_db: number | null;
    mean_delta_lufs: number | null;
    worst_delta_lufs: number | null;
    mean_snr_ref_db: number | null;
    mean_snr_ours_db: number | null;
  };
  items: CompareItem[];
}

/** Result of applying a tag_from_path regex to the tracks of an album (pattern builder preview). */
export interface RegexTest {
  ok: boolean;
  error: string | null;
  matched: number;
  total: number;
  items: { track_id: number; text: string; groups: Record<string, string> | null }[];
}

// --- new purchases and notifications (DESIGN 13.6)
export type PurchaseState = "inbox" | "attention" | "deferred" | "ignored" | "processed";
export interface PurchaseItem {
  id: string;
  state?: PurchaseState;
  processed_at?: string | null;
  signature?: string | null;
  updated?: boolean;
  reason?: MsgText;
  path: string;
  name: string;
  kind: "folder" | "zip";
  size: number;
  flac_count: number;
  found_at: string;
  /** outcome of the automatic mode, kept in memory (DESIGN 14.11) */
  auto: PurchaseAuto | null;
}
export interface PurchaseDiagnosis {
  complete: boolean;
  total: number;
  covered: number;
  restored: boolean;
  attention: boolean;
  problems: Partial<Record<"changed" | "unrecorded" | "missing", string[]>>;
}
export type PurchaseReviewIssues = Partial<Record<"unavailableOutput" | "changedOutput" | "unmatched", string[]>>;
export interface PurchasesView {
  held?: PurchaseItem[];
  queue?: string[];
  items: PurchaseItem[];
  count: number;
  interval_min: number;
  last_check: string | null;
  error: MsgText | null;
  found?: number;
}

export type NotificationKind = "ntfy" | "gotify" | "webhook";
export interface NotificationTarget {
  id: number;
  name: string;
  kind: NotificationKind;
  enabled: boolean;
  events: string[];
  url: string;
  has_token: boolean;
  priority?: number;
  topic?: string;
  template?: string;
  header_names?: string[];
  last: { at: string | null; ok: boolean | null; message: MsgText };
}
export interface NotificationsView {
  targets: NotificationTarget[];
  events: Record<string, MsgText>;
  default_template: string;
  placeholders: string[];
  language: "it" | "en";
}
/** write-only: `token` / `headers` left undefined keep the stored value */
export interface NotificationInput {
  name: string;
  kind: NotificationKind;
  enabled: boolean;
  events: string[];
  url: string;
  topic?: string;
  priority?: number;
  token?: string | null;
  template?: string;
  headers?: Record<string, string> | null;
}

// --- media servers (DESIGN 14.9)
export type MediaServerKind = "navidrome" | "jellyfin" | "plex";
export interface MediaServer {
  id: number;
  name: string;
  kind: MediaServerKind;
  enabled: boolean;
  url: string;
  has_secret: boolean;
  destinations: Destination[];
  path_map: { from: string; to: string }[];
  timeout: number;
  username?: string;
  scan?: "partial" | "full";
  sections?: string[];
  last: { at: string | null; ok: boolean | null; message: MsgText };
}
export interface MediaServersView {
  servers: MediaServer[];
  destinations: Destination[];
  kinds: Record<MediaServerKind, string>;
  default_timeout: number;
}
/** write-only: `secret` left null keeps the stored value, "" clears it */
export interface MediaServerInput {
  name: string;
  kind: MediaServerKind;
  enabled: boolean;
  url: string;
  username?: string;
  secret?: string | null;
  scan?: "partial" | "full";
  sections?: string[];
  destinations: Destination[];
  path_map: { from: string; to: string }[];
  timeout: number;
}

export type SubsonicFormat = "" | "FLAC" | "MP3";
export interface SubsonicDeviceInput {
  folder_ids?: number[] | null;
  profile_id?: number | null;
  name: string;
  format: SubsonicFormat;
}
export interface SubsonicDevice extends SubsonicDeviceInput {
  username: string;
}
export interface SubsonicSettings {
  enabled: boolean;
  devices: SubsonicDevice[];
}
export interface SubsonicCredentials {
  username: string;
  password: string;
}

export type VersionEvidence = "audio" | "release" | "group" | "selection" | "barcode" | "metadata" | "durations";
export interface EditionTrack {
  disc: number;
  number: number | null;
  title: string;
  duration: number;
  audio: number | null;
}
export interface WorkspaceVersions {
  workspace_id: number;
  groups: { album_ids: number[]; manual?: boolean; reasons: VersionEvidence[]; titles_now_match: boolean; token: string }[];
  albums: Record<number, { bytes: number; cover: [number, number] | null; tags: Record<string, string[]>; tracks: EditionTrack[] }>;
}

export type VersionReviewRequest = { workspace_id: number } & (
  | { action: "choose"; manual_ids?: number[]; token: string; album_id: number }
  | { action: "distinct"; token: string }
  | { action: "restore"; album_id: number }
);

export interface VersionIntegrationInput {
  manual_ids?: number[];
  workspace_id: number;
  group: string;
  audio_album_id: number;
  donor_album_id: number;
  mapping: Record<number, number | null>;
  fields: Record<number, string[]>;
  take_cover: boolean;
}

export type IntegrationTrack = Omit<EditionTrack, "audio"> & { id: number };
export interface IntegrationField {
  key: string;
  category: "missing" | "conflict" | "edition";
  before: Tags;
  after: Tags;
  final: Tags;
  selected: boolean;
  source: "donor" | "audio";
}

export interface VersionIntegrationPreview {
  token: string;
  ready: boolean;
  tracks: (IntegrationTrack & {
    donor_id: number | null;
    match: "manual" | "keep" | "auto" | "unresolved";
    fields: IntegrationField[];
    cover_changed: boolean;
    names: Record<string, { original: string[]; international: string[]; combined: string[] }>;
  })[];
  donors: IntegrationTrack[];
  unmatched_donor_ids: number[];
  cover: { hash: string; width: number; height: number; track_id?: number; file?: string } | null;
  excluded_album_ids: number[];
}

export interface LibraryFolder {
  id: number;
  path: string;
  kind: "export" | "reference";
  available: boolean;
  scanned_at: string | null;
  albums: number;
  tracks: number;
}
export interface LibraryScan {
  scan_id: string | null;
  status: "idle" | "running" | "done" | "cancelled" | "error";
  folder_id: number | null;
  path: string | null;
  files: number;
  albums: number;
  skipped: number;
  error: MsgText | null;
}
export interface LibraryAlbum {
  edition_tag?: string | null;
  variants?: { id: number; codec: string; format?: string; tracks?: number }[];
  source: string | null;
  id: number;
  folder_id: number;
  folder: string;
  kind: LibraryFolder["kind"];
  artist: string;
  title: string;
  edition: string | null;
  provider: string | null;
  track_count: number;
  formats: string[];
  cover: boolean;
  available: boolean;
}
export interface LibraryTrack {
  size: number;
  channels: number;
  sample_rate: number;
  id: number;
  path: string;
  title: string;
  artist: string;
  disc: number | null;
  track: number | null;
  format: string;
  duration: number;
  available: boolean;
}
export interface LibraryQuality {
  codec: string | null;
  sample_rate: number | null;
  depth: string | null;
  bitrate: number | null;
  bitrate_mode: string | null;
}
export interface LibraryAlbumTrack extends LibraryTrack {
  issue?: "offline" | "rootChanged" | "changed" | "missing" | "unreadable" | null;
  playback?: LibraryTrackResult;
  matched: boolean;
  tags: Tags;
  bitrate: number | null;
  bitrate_mode: string | null;
  embedded_cover: boolean;
}
export type MetadataCategory = "albumTags" | "trackTags" | "artistic" | "technical" | "identifiers" | "custom";
export interface LibraryMetadata {
  policy?: {
    groups: Record<Exclude<MetadataCategory, "custom">, string[]>;
    required: string[];
    recommended: string[];
    credits: string[];
  };
  tags: Record<number, Tags | null>;
  album_fields: string[];
  extras: { path: string; size: number }[];
}
export interface EditionOption {
  format_ids?: number[];
  id: number | null;
  title: string;
  state: "member" | "suggestion" | "rejected";
  edition: string | null;
  label?: string;
  formats?: string[];
  quality?: string[];
  mastering?: string | null;
  folder?: string;
  tracks?: number;
  preferred: boolean;
  available: boolean;
}

export interface LibraryAlbumResult extends LibraryAlbum {
  publication?: Publication;
  edition_count?: number;
  copy_count?: number;
  favorite_missing?: boolean;
  year: string | null;
  matched_tracks: number;
}
export interface LibraryTrackResult extends LibraryTrack {
  bitrate: number | null;
  bitrate_mode: string | null;
  variants?: { id: number; album_id: number; codec: string }[];
  album: LibraryAlbum;
  tags: Record<string, string[]>;
}
export interface LibraryFacetValue {
  key: string;
  value: string;
  tracks: number;
}
export const libraryFacets = ["artist", "genre", "year", "label", "format", "resolution", "source", "missing"] as const;
export type LibraryFacet = (typeof libraryFacets)[number];
export type LibraryFilters = Partial<Record<LibraryFacet, string[]>>;
export const libraryTagFields = ["genre", "albumartist", "year", "composer", "work", "performer", "conductor", "grouping", "label"] as const;
export type LibraryTagField = (typeof libraryTagFields)[number];
export type LibraryArtistRole = "main_artist" | "guest_artist" | "credit";
export type CreditRole = "credit_main" | "credit_guest" | "credit_composer" | "credit_producer" | "credit_performer" | "credit_conductor" | "credit_remixer";
export type LibraryQuery = LibraryFilters & { edition_profile?: number; metric?: string; preferred_format?: string; q?: string; folder_id?: number; drill?: string[]; directory?: string };
export interface LibraryGroup extends LibraryFacetValue {
  roles?: Partial<Record<CreditRole, number>>;
  albums: number;
}
export interface LibraryDirectory {
  folder_id: number;
  name: string;
  path: string;
  tracks: number;
  albums: number;
}
export type LibraryQueueQuery = LibraryQuery & { album_ids?: number[]; track_ids?: number[]; scope?: "matches" | "albums" };
export type LibraryTrackAvailability = "available" | "offline" | "stale" | "missing";
export interface LibraryMatches {
  workspace_id: number | null;
  albums: Record<string, {
    album: LibraryAlbum;
    kind: "audio" | "release" | "metadata";
    basis: string[];
    different_edition: boolean;
    isrc_common?: number; isrc_incoming?: number; isrc_existing?: number;
    edition_unspecified?: boolean;
    publication_differences?: string[];
    different_resolution: boolean;
    resolution: [number, number][];
    incoming_resolution: [number, number][];
    partial: boolean;
    matched_tracks: number;
    workspace_tracks: number;
    library_tracks: number;
  }[]>;
}


export interface ListeningOptions {
  enabled: boolean;
  retention_days: number;
  generation: number;
  started_at: number | null;
  excluded_devices: string[];
  /** Last.fm scrobbling is on: playback is measured even without shared history. */
  scrobbling: boolean;
}

export interface LastfmState {
  api_key: "env" | "setting" | "none";
  secret: "env" | "setting" | "none";
  user: string | null;
  enabled: boolean;
  suggestions: boolean;
  suggestions_review?: boolean;
  error: "credentials" | "reconnect" | null;
  pending: number;
}

export interface ListeningReport {
  id: string;
  track_id: number;
  generation: number;
  started_at: number;
  seconds: number;
  coverage: number;
}

export interface ListeningTrack {
  duration: number;
  track_id: number;
  album_id: number;
  title: string;
  artist: string;
  album: string;
}

export interface ListeningEvent extends ListeningTrack {
  source: "flacflow" | "subsonic";
  source_format: string | null;
  id: string;
  played_at: number;
  available: boolean;
  seconds: number | null;
  coverage: number | null;
}

export interface ListeningSummary {
  title: string;
  subtitle: string;
  plays: number;
  seconds: number;
  unknown: number;
}

export interface Discovery {
  albums: LibraryAlbum[];
  featured: number | null;
  recent: number[];
  more: boolean;
  sample: number[];
  hires: number[];
  genres: { name: string; ids: number[] }[];
  decades: Record<string, string[]>;
}

export interface ListeningDashboard {
  timezone: string;
  today: string;
  calendar_start: string;
  calendar: ListeningSummary[];
  explored: number;
  indexed: number;
  genres: { name: string; before: number; after: number }[];
  resume: LibraryAlbum[];
  forgotten: LibraryAlbum[];
  unplayed: LibraryAlbum[];
  history: ListeningEvent[];
  more: boolean;
  plays: number;
  seconds: number;
  unknown: number;
  completed: number;
  trend: ListeningSummary[];
  hours: ListeningSummary[];
  weekdays: ListeningSummary[];
  artists: ListeningSummary[];
  albums: ListeningSummary[];
  tracks: ListeningSummary[];
  unfinished: ListeningTrack[];
  unfinished_albums: (ListeningTrack & { completed: number; total: number })[];
  rediscover: ListeningTrack[];
  old_favorites: ListeningTrack[];
  unheard: ListeningTrack[];
}


export interface SharedTrack extends ListeningTrack {
  disc: number | null;
  track: number | null;
  cover: boolean;
  sample_rate: number | null;
  channels: number | null;
  size: number;
}

export interface SharedEntry {
  track_id: number;
  item: SharedTrack | null;
}

export interface SharedPlaylist {
  id: number;
  name: string;
  revision: number;
  count: number;
  comment: string;
  updated_at: number;
}

export interface SharedPlaylistDetail extends SharedPlaylist {
  items: SharedEntry[];
}

export interface SharedCollections {
  playlists: SharedPlaylist[];
  favorites: SharedEntry[];
}

export interface SharedFavoriteStatus {
  starred: boolean;
  available: boolean;
}

export interface RipNotes {
  logs: { file: string; tool: string; errors: boolean; no_errors: boolean; accurate: boolean; unverified: boolean }[];
  cues: { file: string; pre: number[] }[];
  partial: boolean;
}

export const consistencyChecks = ["paths", "required", "extra", "formats", "artists", "album", "covers", "gain"] as const;
export type CheckGroup = typeof consistencyChecks[number];
export type ConsistencyOptions = { overrides: Record<string, number>; profile_id: number; checks: CheckGroup[]; flac: "auto" | "flac" | "flac_lite" };
export type CheckPolicy = ConsistencyOptions & {
  profile: string; precision: string; cover_min: number; intl_format: string;
  destinations: Record<string, {
    profile: string; profile_id: number; enabled: boolean; codec: string; template: string; base: string; encoder?: string; encoder_id?: number;
    id3?: string; artist_mode: NonNullable<DestinationConfig["artist_mode"]>; artist_separator: string;
    intl_titles: string; replaygain: string; cover: { mode: string; max_px: number }; folder_cover: unknown;
  }>;
  rules: { id: number | null; type: string; tags?: string[]; recommended?: string[]; from_schema?: boolean }[];
};
export type CheckState = "partial" | "ok" | "review" | "unknown" | "different" | "error";
export type CheckIssue = {
  group: CheckGroup | "destination" | "read"; key: string; actual: unknown; expected: unknown; state: CheckState; rule: number | null;
};
export type ComparedFile = { skipped: CheckGroup[]; credits?: Record<string, string[]>; path: string; album: string; format: string; destination: string; id3?: string; status: CheckState; issues: CheckIssue[] };
export type ConsistencyReport = {
  consistency: true; policy: CheckPolicy; folder: string; started_at: string; total: number;
  error: MsgText; cancelled: boolean; files: ComparedFile[];
};

export type SimilarProvider = "qobuz" | "itunes" | "spotify" | "tidal";
export type SimilarLinks = Partial<Record<SimilarProvider, string>>;
export interface SimilarItem {
  local: { id: number; title: string; edition: string | null; formats: string[]; cover: boolean }[];
  /** Last.fm results may have no MusicBrainz ID. */
  id: string | null;
  sources: ("listenbrainz" | "lastfm")[];
  artist: string;
  album: string;
  detail: string;
  basis: "artist" | "tracks" | "popular";
}
type SuggestionProblem = "unavailable" | "timeout" | "rate_limit" | "invalid";

export interface SimilarResult {
  matched: boolean;
  partial: boolean;
  musicbrainz?: SuggestionProblem | null;
  listenbrainz?: SuggestionProblem | null;
  lastfm: "pro_required" | "suggestion_key" | SuggestionProblem | null;
  items: SimilarItem[];
}

import type { RuleMode } from "./normalization";
import type { PresetCollection } from "../hooks/useEqPresets";
import type { AlbumCredits, WorkspaceArtistCredits, WorkspaceArtistDecision } from "./artistCredits";
import type {
  CheckPolicy, ConsistencyOptions, ConsistencyReport, UsbPreview, LibraryFolder, LibraryScan, LibraryAlbum, LibraryTrack, LibraryMatches, LibraryTrackAvailability,
  LibraryAlbumResult, LibraryAlbumTrack, LibraryQuality, LibraryMetadata, LibraryTrackResult, LibraryFacet, LibraryFacetValue, LibraryQueueQuery,
  LibraryArtistRole, LibraryDirectory, LibraryGroup, LibraryTagField,
  Discovery, ListeningDashboard, ListeningOptions, ListeningReport,
  SharedCollections, SharedFavoriteStatus, SharedPlaylist, SharedPlaylistDetail,
  PurchaseComparison, PurchaseChoice,
  WorkspaceVersions,
  VersionReviewRequest,
  VersionIntegrationInput,
  VersionIntegrationPreview,
  RipNotes,
  TagCoverage,
  ReviewCorrection,
  AutoOptions,
  BackupView,
  AutomaticState,
  AutomaticSimulation,
  HintsTest,
  AppConfig,
  CompareBrowse,
  CompareReport,
  CompareState,
  CompareWsTrack,
  AlbumDiff,
  RegexTest,
  AlbumSummary,
  AlbumGroupingMode,
  AlbumGroupingPreview,
  AlbumTracks,
  AllTracks,
  BrowseResult,
  BulkAction,
  BulkPreview,
  ArchiveGroupChoice,
  ArchiveKeepFrom,
  ArchiveMoveInfo,
  ArchivePreview,
  ConflictPolicy,
  Destination,
  CleanupPreview,
  CleanupJobState,
  HistoryFileInfo,
  DestCheckState,
  FolderCheckReport,
  RestructurePreview,
  RestructureReport,
  RestructureRequest,
  RestructureState,
  FolderCheckState,
  PlayerCopyCatalog,
  PlayerCopyFolders,
  PlayerCopyRequest,
  PlayerCopyPreview,
  PlayerCopyState,
  HistoryRunInfo,
  EncoderProfile,
  GeneralSettings,
  IntlImportMode,
  IntlImportPreview,
  IntlEdit,
  IntlCreditEdit,
  IntlExportPreviewRequest,
  HintDestination,
  IntlExportProjection,
  IntlTitles,
  IntlTitleMode,
  IntlPreference,
  LastfmState,
  ScrobbleCheck,
  EditionEvidence,
  OnlineFill,
  OnlineFillEdit,
  ReviewCommit,
  BulkFillEdit,
  BulkFillState,
  MediaServer,
  MediaServerInput,
  HookSettingInput,
  HooksView,
  MediaServersView,
  SubsonicSettings,
  SubsonicDevice,
  SubsonicDeviceInput,
  SubsonicCredentials,
  NotificationInput,
  NotificationTarget,
  NotificationsView,
  PurchaseDiagnosis,
  PurchaseReviewIssues,
  PurchasesView,
  PurchaseState,
  SourceCatalog,
  ImportMode,
  ImportPreview,
  RegexTestResult,
  EncoderProfileInput,
  ExportPlan,
  Tags,
  IntegrityState, AlbumIntegrity, TrackIntegrity, AlbumAnalysis, TrackAnalysis,
  AnalysisState,
  LyricsRequest,
  LyricsState,
  ArtistOutput,
  ExportProfile,
  FolderListing,
  ExportProfileCreate,
  ExportProfileInput,
  ExportRun,
  ExportSettings,
  RunItem,
  EditItem,
  FolderImage,
  CoverProbe,
  PreparedCover,
  CoverSearchResult,
  HistoryResult,
  EditTimelineState,
  TimelineEntry,
  TimelineTrackDiff,
  PictureAction,
  UploadedPicture,
  Hints,
  PipelinePreview,
  PipelineRequest,
  ProviderDef,
  ProvidersResponse,
  RuleDef,
  RuleTypeInfo,
  TemplatePreview,
  WorkspaceInfo,
  SimilarItem, SimilarLinks, SimilarResult,
} from "./types";

import { enqueueHistory, pendingHistory } from "./historyQueue";
import { getLang, msgText, type Msg, type MsgText } from "../i18n/core";

const json = (body: unknown) => ({ body: JSON.stringify(body) });

export type ExportPlanInput = {
  workspace_id?: number;
  profile_id: number;
  destinations: string[];
  album_ids: number[] | null;
  force_tracks?: number[];
  album_folder_suffixes?: Record<number, string>;
};

// Relative URLs on purpose: the app may be served behind a reverse proxy / under a path.
export class ApiError extends Error {
  status: number;
  /** stable code of the server's message (DESIGN 15.3), "" for a plain text */
  code: string;
  constructor(status: number, message: string, code = "") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** `detail` of an error response: a message `{code, params, message}` (rendered here by code), with optional
 * `errors` (settings import: a list of messages); older servers sent plain text. */
export function errorFromDetail(status: number, detail: unknown, fallback: string): ApiError {
  const d = detail as (Msg & { errors?: Msg[] }) | string | null | undefined;
  if (typeof d === "string") return new ApiError(status, d);
  if (d && typeof d === "object" && typeof d.code === "string") {
    const lines = [msgText(d), ...(Array.isArray(d.errors) ? d.errors.map((e) => msgText(e)) : [])].filter(Boolean);
    return new ApiError(status, lines.join("\n"), d.code);
  }
  if (Array.isArray(d)) return new ApiError(status, d.map((e: { msg?: string }) => e.msg ?? JSON.stringify(e)).join("\n"));
  return new ApiError(status, d ? JSON.stringify(d) : fallback);
}

/** Sent with every request. `X-FlacFlow` is the CSRF guard: the server refuses state-changing calls without it,
 * so a page on another site (which cannot add a custom header without a CORS preflight) cannot drive the API.
 * `X-FlacFlow-Lang` tells the server which language to write messages in (DESIGN 15.3). */
export const apiHeaders = (): Record<string, string> => ({ "X-FlacFlow": "1", "X-FlacFlow-Lang": getLang() });

export async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...apiHeaders(), ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail: unknown;
    try {
      detail = ((await res.json()) as { detail?: unknown }).detail;
    } catch {
      /* not JSON */
    }
    throw errorFromDetail(res.status, detail, res.statusText);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

function writeHistory<T extends HistoryResult = HistoryResult>(url: string, init: RequestInit) {
  return enqueueHistory("edit", () => request<T>(url, init));
}

export type WorkspacePreferences = {
  view: "albums" | "tracks" | "review"; profileId?: number; destinations?: Record<Destination, boolean>;
};
export type SavedWorkspace = {
  archive_paths: string[]; zip_bytes?: number; preferences?: WorkspacePreferences;
  archives: number; released?: boolean; restore_bytes?: number; id: number; saved: string; name: string; roots: string[]; albums: number; pending: number; size: number;
};

export interface Listener { id: number; name: string; is_default: boolean }
export interface ListenerContents { name: string; devices: string[]; favorites: number; playlists: number; plays: number }

const listeners = "api/library/listeners";
const scopeQuery = (scope: number, sep = "?") => scope ? sep + "profile_id=" + scope : "";

export const api = {
  listeners: () => request<Listener[]>(listeners, { cache: "no-store" }),
  listenerContents: (id: number) => request<ListenerContents>(listeners + "/" + id, { cache: "no-store" }),
  saveListener: (name: string, id?: number) => request(listeners + (id ? "/" + id : ""), {
    method: id ? "PUT" : "POST", ...json({ name }),
  }),
  defaultListener: (id: number) => request(listeners + "/" + id + "/default", { method: "PUT" }),
  removeListener: (id: number, contents: ListenerContents) => request(listeners + "/" + id, {
    method: "DELETE", ...json(contents),
  }),
  retentionDays: () => request<number>("api/export-history/activity/retention"),
  saveRetentionDays: (days: number) => request<number>(`api/export-history/activity/retention?days=${days}`, { method: "PUT" }),
  replacePurchase: (id: number, other: number, options: { comparison: string; pairs: PurchaseChoice["pairs"]; audio: boolean; cover: boolean; tags: boolean; keep_tags?: string[]; token?: string; selected?: number[]; same_edition?: boolean; confirm_replace?: boolean }) =>
    request<{ days: number; free: number; token: string; files: { index: number; name: string; target: string; source: string; keys: string[]; size: number }[] }>(
      `api/library/matches/${id}/${other}/add`, { method: "POST", ...json({ ...options, operation: "replace" }) }),
  activities: () => request<{ batch: string; created: string; count: number; status: string; folder: string }[]>("api/export-history/activity/list"),
  activityPlan: (batch: string) =>
    request<{ token: string; ready: boolean; references: string[]; files: { id: number; kind: string; state: string; path: string; previous: string; expires?: string }[] }>(`api/export-history/activity/${batch}`),
  reverseActivity: (batch: string, token: string) =>
    request<{ paths: number }>(`api/export-history/activity/${batch}/undo?token=${token}`, { method: "POST" }),
  previewSource: (id: number, path: string) =>
    request<{ count: number; tracks?: number; names: string[]; matches: string[]; size: number | null; capped: boolean }>(
      `api/workspace/${id}/append-preview?${new URLSearchParams({ path })}`),
  relink: ({ id, saved }: SavedWorkspace, archive: string, path: string) =>
    request<void>(`api/suspended/${id}/relink?${new URLSearchParams({ saved, archive })}`, { method: "POST", ...json({ path }) }),
  appendSource: (id: number, path: string) =>
    request<void>(`api/workspace/${id}/append`, { method: "POST", ...json({ path }) }),
  releaseSaved: ({ id, saved }: SavedWorkspace) =>
    request<void>(`api/suspended/${id}/release?${new URLSearchParams({ saved })}`, { method: "POST" }),
  discardSaved: ({ id, saved }: SavedWorkspace) =>
    request<void>(`api/suspended/${id}?${new URLSearchParams({ saved })}`, { method: "DELETE" }),
  suspended: () => request<SavedWorkspace[]>("api/suspended"),
  suspend: (id: number, name: string, pending: number, preferences: WorkspacePreferences) =>
    request<void>(`api/workspace/${id}/suspend?${new URLSearchParams({ name, pending: String(pending) })}`, { method: "POST", ...json(preferences) }),
  resume: ({ id, saved }: SavedWorkspace) =>
    request<void>(`api/suspended/${id}/resume?${new URLSearchParams({ saved })}`, { method: "POST" }),
  version: () =>
    request<{
      version: string;
      channel?: "stable" | "edge" | "local";
      base_version?: string | null;
      commit?: string | null;
      build_date?: string | null;
      schema_revision?: string | null;
    }>("api/version"),
  browse: (path: string) =>
    request<BrowseResult>(`api/browse?path=${encodeURIComponent(path)}`),
  sourceCatalog: (refresh = false) =>
    request<SourceCatalog>(refresh ? "api/source/catalog?refresh=true" : "api/source/catalog?incremental=true"),
  sourcePreview: () => request<SourceCatalog>("api/source/catalog?preview=true"),
  sourceCoverUrl: (path: string) => `api/source/cover?path=${encodeURIComponent(path)}`,
  workspace: () => request<WorkspaceInfo>("api/workspace"),
  previewIntlImport: (workspace_id: number, offset: number) =>
    request<IntlImportPreview>(`api/workspace/intl-import?${new URLSearchParams({ workspace_id: String(workspace_id), offset: String(offset) })}`),
  resolveIntlImport: (workspace_id: number, action: "restore" | "keep", token?: string) =>
    writeHistory("api/workspace/intl-import", { method: "POST", ...json({ workspace_id, action, token }) }),
  workspaceArtistCredits: () => request<WorkspaceArtistCredits>("api/workspace/artist-credits"),
  confirmArtistCredit: (decision: WorkspaceArtistDecision) =>
    writeHistory<HistoryResult & { tracks_changed: number }>("api/workspace/artist-credits", {
      method: "POST", ...json(decision),
    }),
  openWorkspace: (path: string | string[]) =>
    request<WorkspaceInfo>("api/workspace/open", {
      method: "POST",
      body: JSON.stringify(Array.isArray(path) ? { paths: path } : { path }),
    }),
  previewRemoveAlbums: (workspace_id: number, album_ids: number[]) =>
    request<{ token: string; processed_sources: number; track_count: number; unexported: number; close: boolean; reset_history: boolean }>(
      "api/workspace/remove-albums", { method: "POST", ...json({ workspace_id, album_ids }) }),
  removeAlbums: (workspace_id: number, album_ids: number[], token: string) =>
    request<{ removed: number; closed: boolean }>("api/workspace/remove-albums", {
      method: "POST", ...json({ workspace_id, album_ids, token }),
    }),
  closeWorkspace: (discard = false, id?: number) => request<void>(`api/workspace${discard ? "?discard=true" : ""}`, { method: "DELETE", headers: id ? { "X-FlacFlow-Workspace": String(id) } : {} }),
  libraryDiscovery: (offset: number, signal: AbortSignal, preferred: string) =>
    request<Discovery>(`api/library/discovery?offset=${offset}&preferred_format=${preferred}`, { signal }),
  libraryFolderArtists: () => request<{ total: number; folders: Record<number, number> }>("api/library/folders/artists"),
  libraryFolders: () => request<LibraryFolder[]>("api/library/folders"),
  libraryScan: () => request<LibraryScan>("api/library/scan"),
  libraryAdd: (path: string) => request<LibraryScan>("api/library/folders", { method: "POST", body: JSON.stringify({ path }) }),
  libraryRefresh: (id: number) => request<LibraryScan>(`api/library/folders/${id}/refresh`, { method: "POST" }),
  libraryRemove: (id: number) => request<void>(`api/library/folders/${id}`, { method: "DELETE" }),
  libraryCancel: () => request<LibraryScan>("api/library/scan/cancel", { method: "POST" }),
  libraryAlbums: (query: URLSearchParams, signal: AbortSignal) =>
    request<{ items: LibraryAlbumResult[]; total: number }>(`api/library/albums?${query}`, { signal }),
  libraryTracks: (query: URLSearchParams, signal: AbortSignal) =>
    request<{ items: LibraryTrackResult[]; total: number }>(`api/library/tracks?${query}`, { signal }),
  libraryStatistics: (signal: AbortSignal) =>
    request<{
      albums: number; tracks: number; artists: number; seconds: number; files: number; bytes: number; legacy: number;
      groups: Record<string, { metric: string; label: string; count: number; bytes: number }[]>;
    }>("api/library/statistics", { signal }),
  libraryGenres: (signal: AbortSignal) =>
    request<{ value: string; albums: number }[]>("api/library/genres", { signal }),
  libraryFacets: (signal: AbortSignal, preferred: string) =>
    request<{ facets: Record<LibraryFacet, LibraryFacetValue[]>; legacy_tracks: number }>(`api/library/facets?preferred_format=${preferred}`, { signal }),
  libraryArtists: (role: LibraryArtistRole, query: URLSearchParams, signal: AbortSignal) =>
    request<{ items: LibraryGroup[]; total: number }>(`api/library/artists/${role}?${query}`, { signal }),
  libraryTagValues: (field: LibraryTagField, query: URLSearchParams, signal: AbortSignal) =>
    request<{ items: LibraryGroup[]; total: number }>(`api/library/tags/${field}?${query}`, { signal }),
  libraryDirectories: (query: URLSearchParams, signal: AbortSignal) =>
    request<{ items: LibraryDirectory[] }>(`api/library/directories?${query}`, { signal }),
  libraryQueue: (body: LibraryQueueQuery) =>
    request<{ items: LibraryTrackResult[]; unavailable: number }>("api/library/queue", { method: "POST", ...json(body) }),
  libraryMissing: (body: { scope: "albums" | "tracks"; ids: number[] }) =>
    request<{ paths: string[]; albums: number; checked: number; token: string }>("api/library/missing", { method: "POST", ...json(body) }),
  libraryForgetMissing: (body: { scope: "albums" | "tracks"; ids: number[]; token: string }) =>
    request<{ removed: number }>("api/library/missing", { method: "POST", ...json(body) }),
  libraryInspect: (cursor: number, signal: AbortSignal) =>
    request<{ cursor: number | null; checked: number; items: { id: number; path: string; duplicate: string | null; available: boolean }[] }>(
      `api/library/inspection?cursor=${cursor}`, { signal }),
  similarAlbums: (id: number, signal: AbortSignal, lastfm: boolean) =>
    request<SimilarResult>(`api/library/albums/${id}/similar?use_lastfm=${lastfm}`, { method: "POST", signal }),
  similarArtists: (artist: string, signal: AbortSignal, lastfm: boolean) =>
    request<SimilarResult>(`api/library/artists/similar?use_lastfm=${lastfm}`, { method: "POST", signal, ...json({ artist }) }),
  similarLinks: (kind: "artist" | "album", item: SimilarItem, country: "us" | "it", signal: AbortSignal) => {
    if (item.sources.includes("listenbrainz"))
      return request<SimilarLinks>(`api/library/similar/${kind}/${item.id}/links?country=${country}`, { signal });
    const query = new URLSearchParams({ artist: item.artist, album: item.album, country });
    if (item.id) query.set("mbid", item.id);
    return request<SimilarLinks>(`api/library/similar/${kind}/links?${query}`, { signal });
  },
  libraryEditions: (id: number, profile: number) =>
    request<{ items: import("./types").EditionOption[] }>(`api/library/albums/${id}/editions?profile_id=${profile}`, { cache: "no-store" }),
  chooseEdition: (id: number, profile: number, other: number, action: string, formats?: number[], other_formats?: number[]) =>
    request(`api/library/albums/${id}/editions?profile_id=${profile}`, { method: "POST", ...json({ other, action, formats, other_formats }) }),
  libraryAlbum: (id: number) => request<{ album: LibraryAlbum; tracks: LibraryTrack[] }>(`api/library/albums/${id}`),
  libraryBrowseAlbum: (id: number, query: URLSearchParams, signal: AbortSignal) =>
    request<{ album: LibraryAlbumResult; tracks: LibraryAlbumTrack[]; quality: Record<number, LibraryQuality> }>(
      `api/library/albums/${id}?${query}`, { signal },
    ),
  libraryMetadata: (id: number, signal: AbortSignal) =>
    request<LibraryMetadata>(`api/library/albums/${id}/metadata`, { signal, cache: "no-store" }),
  libraryListeningOptions: (scope = 0) => request<ListeningOptions>("api/library/listening/options" + scopeQuery(scope), { cache: "no-store" }),
  configureLibraryListening: (body: Pick<ListeningOptions, "enabled" | "retention_days">, scope = 0) =>
    request<ListeningOptions>("api/library/listening/options" + scopeQuery(scope), { method: "PUT", ...json(body) }),
  excludeListeningDevice: (username: string, excluded: boolean, scope = 0) =>
    request<ListeningOptions>(`api/library/listening/devices/${encodeURIComponent(username)}` + scopeQuery(scope), { method: "PUT", ...json({ excluded }) }),
  libraryListeningReport: (body: ListeningReport, profileId = 1) =>
    request<void>(`api/library/listening/report${profileId === 1 ? "" : `?profile_id=${profileId}`}`, { method: "POST", ...json(body), keepalive: true }),
  libraryNowPlaying: (body: Pick<ListeningReport, "track_id" | "generation">, profileId = 1) =>
    request<void>(`api/library/listening/now-playing${profileId === 1 ? "" : `?profile_id=${profileId}`}`, { method: "POST", ...json(body) }),
  libraryListening: (days: number, page: number, signal: AbortSignal, scope = 0) =>
    request<ListeningDashboard>(`api/library/listening?days=${days}&page=${page}` + scopeQuery(scope, "&"), { signal, cache: "no-store" }),
  clearLibraryListening: (id?: string, scope = 0) =>
    request<void>(`api/library/listening${id ? `/${encodeURIComponent(id)}` : ""}` + scopeQuery(scope), { method: "DELETE" }),
  sharedCollections: (scope = 0) => request<SharedCollections>("api/library/shared" + scopeQuery(scope), { cache: "no-store" }),
  sharedPlaylist: (id: number, signal?: AbortSignal, scope = 0) =>
    request<SharedPlaylistDetail>(`api/library/shared/playlists/${id}` + scopeQuery(scope), { signal, cache: "no-store" }),
  createSharedPlaylist: (name: string, track_ids: number[], scope = 0) =>
    request<SharedPlaylist>("api/library/shared/playlists" + scopeQuery(scope), { method: "POST", ...json({ name, track_ids }) }),
  updateSharedPlaylist: (id: number, body: { name: string; revision: number; track_ids: number[] }, scope = 0) =>
    request<SharedPlaylist>(`api/library/shared/playlists/${id}` + scopeQuery(scope), { method: "PUT", ...json(body) }),
  removeSharedPlaylist: (id: number, revision: number, scope = 0) =>
    request<void>(`api/library/shared/playlists/${id}?revision=${revision}` + scopeQuery(scope, "&"), { method: "DELETE" }),
  sharedFavorite: (id: number, scope = 0) =>
    request<SharedFavoriteStatus>(`api/library/shared/favorites/${id}` + scopeQuery(scope), { cache: "no-store" }),
  setSharedFavorite: (id: number, starred: boolean, scope = 0) =>
    request<void>(`api/library/shared/favorites/${id}` + scopeQuery(scope), { method: "PUT", ...json({ starred }) }),
  libraryTrackAvailability: (track_ids: number[], signal?: AbortSignal) =>
    request<Record<number, LibraryTrackAvailability>>("api/library/tracks/availability", { method: "POST", ...json({ track_ids }), signal }),
  libraryPlaylistM3u8: (track_ids: number[]) =>
    request<{ contents: string; skipped: number }>(track_ids.length > 5000 ? "api/library/playlists/build" : "api/library/playlists/m3u8", { method: "POST", ...json({ track_ids }) }),
  libraryTrackReplayGain: (id: number, signal?: AbortSignal) =>
    request<Tags>(`api/library/tracks/${id}/replaygain`, { signal }),
  addPurchase: (id: number, other: number, comparison: string, pairs: PurchaseChoice["pairs"], token?: string, selected: number[] = [], same_edition = false) =>
    request<{ token: string; target: string; files: { index: number; name: string; status: string; size: number; audio: boolean }[] }>(
      `api/library/matches/${id}/${other}/add`, { method: "POST", ...json({ comparison, pairs, token, selected, same_edition }) }),
  compareEditions: (a: number, b: number) => request<Pick<PurchaseComparison, "left" | "right">>(`api/library/compare-editions/${a}/${b}`),
  discardChoice: (id: number, token: string) => request(`api/library/discard-choice/${id}`, { method: "POST", ...json({ token, action: "clear" }) }),
  purchaseCompare: (id: number, other: number) => request<PurchaseComparison>(`api/library/matches/${id}/${other}`),
  savePurchase: (id: number, other: number, choice: PurchaseChoice) =>
    request<PurchaseComparison>(`api/library/matches/${id}/${other}`, { method: "POST", ...json(choice) }),
  libraryMatches: () => request<LibraryMatches>("api/library/matches"),
  workspaceVersions: () => request<WorkspaceVersions>("api/workspace/versions"),
  compareSelectedVersions: (body: { workspace_id: number; album_ids: number[] }) =>
    request<WorkspaceVersions>("api/workspace/versions/compare", { method: "POST", ...json(body) }),
  resolveVersions: (body: VersionReviewRequest) => request<void>("api/workspace/versions", { method: "POST", ...json(body) }),
  previewVersionIntegration: (body: VersionIntegrationInput, signal?: AbortSignal) =>
    request<VersionIntegrationPreview>("api/workspace/versions/integration/preview", { method: "POST", ...json(body), signal }),
  applyVersionIntegration: (body: VersionIntegrationInput & { token: string }) =>
    writeHistory("api/workspace/versions/integration/apply", { method: "POST", ...json(body) }),
  albums: () => request<AlbumSummary[]>("api/albums"),
  albumTracks: (id: number) => request<AlbumTracks>(`api/albums/${id}/tracks`),
  undo: (revision?: string | null) => {
    const afterEdit = pendingHistory() === "edit";
    return enqueueHistory("navigate", async (previous) => {
      const expected = afterEdit ? previous?.changeset?.revision : revision;
      if (afterEdit && !expected) return null;
      const query = expected ? `?expected_revision=${encodeURIComponent(expected)}` : "";
      return request<HistoryResult>(`api/workspace/undo${query}`, { method: "POST" });
    });
  },
  redo: (revision?: string | null) => enqueueHistory("navigate", () => {
    const query = revision ? `?expected_revision=${encodeURIComponent(revision)}` : "";
    return request<HistoryResult>(`api/workspace/redo${query}`, { method: "POST" });
  }),
  editTimeline: () => request<EditTimelineState>("api/workspace/timeline"),
  timelineDetails: (entry: TimelineEntry, offset: number) =>
    request<{ total: number; items: TimelineTrackDiff[] }>(
      `api/workspace/timeline/${entry.seq}?revision=${encodeURIComponent(entry.revision)}&offset=${offset}`,
    ),
  moveTimeline: (body: { workspace_id: number; cursor: number; head_revision: string; target: number }) =>
    enqueueHistory("navigate", () => request<HistoryResult>("api/workspace/timeline", { method: "POST", ...json(body) })),
  restoreAlbum: (albumId: number) =>
    writeHistory("api/workspace/restore", {
      method: "POST",
      body: JSON.stringify({ album_id: albumId }),
    }),
  tagCoverage: () => request<TagCoverage>("api/tag-coverage"),
  gridExportHints: (track_ids: number[], signal: AbortSignal) =>
    request<{ destinations: HintDestination[] }>("api/tracks/export-hints", { method: "POST", ...json({ track_ids }), signal }),
  allTracks: () => request<AllTracks>("api/tracks"),
  ruleTypes: () => request<RuleTypeInfo[]>("api/rule-types"),
  providers: () => request<ProvidersResponse>("api/providers"),
  addRuleSuggestion: () => request<RuleDef[]>("api/pipeline/suggestion/add", { method: "POST" }),
  dismissRuleSuggestion: () => request<unknown>("api/pipeline/suggestion/dismiss", { method: "POST" }),
  createProvider: (name: string) =>
    request<ProviderDef>("api/providers", { method: "POST", ...json({ name }) }),
  patchProvider: (id: number, patch: { name?: string; use_common?: boolean; hints?: Hints; auto?: AutoOptions }) =>
    request<ProviderDef>(`api/providers/${id}`, { method: "PATCH", ...json(patch) }),
  testHints: (id: number, hints: Hints | null) =>
    request<HintsTest>(`api/providers/${id}/test-hints`, { method: "POST", ...json({ hints }) }),
  simulateAutomatic: () => request<AutomaticSimulation>("api/automatic/simulate"),
  automatic: () => request<AutomaticState>("api/automatic"),
  deleteProvider: (id: number) => request<void>(`api/providers/${id}`, { method: "DELETE" }),
  duplicateProvider: (id: number) =>
    request<ProviderDef>(`api/providers/${id}/duplicate`, { method: "POST" }),
  createRule: (r: { provider_id: number | null; type: string; params?: Record<string, unknown> }) =>
    request<RuleDef>("api/rules", { method: "POST", ...json(r) }),
  patchRule: (id: number, patch: { params?: Record<string, unknown>; enabled?: boolean }) =>
    request<RuleDef>(`api/rules/${id}`, { method: "PATCH", ...json(patch) }),
  deleteRule: (id: number) => request<void>(`api/rules/${id}`, { method: "DELETE" }),
  reorderRules: (provider_id: number | null, ids: number[]) =>
    request<RuleDef[]>("api/rules/order", { method: "PUT", ...json({ provider_id, ids }) }),
  testPipeline: (body: {
    album_id: number;
    rules?: { type: string; params: Record<string, unknown>; enabled?: boolean }[];
    provider_id?: number;
    common_only?: boolean;
  }) => request<AlbumDiff>("api/pipeline/test", { method: "POST", ...json(body) }),
  uniformTag: (albumId: number, tag: string, values: string[]) =>
    writeHistory(`api/albums/${albumId}/uniform-tag`, { method: "POST", ...json({ tag, values }) }),
  setDiscTotal: (albumId: number, total: number) =>
    writeHistory(`api/albums/${albumId}/set-disc-total`, { method: "POST", ...json({ total }) }),
  /** a finding's one-click action: POST its endpoint (a path of this API) with its params */
  applyFinding: (endpoint: string, params: Record<string, unknown>) =>
    writeHistory(endpoint.replace(/^\//, ""), { method: "POST", ...json(params) }),
  previewReviewCorrections: (key: string, album_ids: number[]) =>
    request<{ items: ReviewCorrection[] }>("api/findings/bulk/preview", { method: "POST", ...json({ key, album_ids }) }),
  applyReviewCorrections: (key: string, items: { album_id: number; token: string }[]) =>
    writeHistory("api/findings/bulk/apply", { method: "POST", ...json({ key, items }) }),
  dismissFinding: (albumId: number, key: string) =>
    request<unknown>(`api/albums/${albumId}/findings/${encodeURIComponent(key)}/dismiss`, { method: "POST" }),
  restoreFinding: (albumId: number, key: string) =>
    request<unknown>(`api/albums/${albumId}/findings/${encodeURIComponent(key)}/restore`, { method: "POST" }),
  testRegex: (body: { pattern: string; source: string; album_id?: number; limit?: number }) =>
    request<RegexTest>("api/pipeline/test-regex", { method: "POST", ...json(body) }),
  previewPipeline: (body: PipelineRequest & { trace?: boolean }) =>
    request<PipelinePreview>("api/pipeline/preview", { method: "POST", ...json(body) }),
  applyPipeline: (body: PipelineRequest & { token: string }) =>
    writeHistory("api/pipeline/apply", { method: "POST", ...json(body) }),
  assignProvider: (body: { album_ids?: number[]; provider_id?: number | null; use_suggestions?: boolean }) =>
    request<{ changed: number }>("api/albums/assign-provider", { method: "POST", ...json(body) }),
  templatePreview: (body: { template: string; album_id?: number; track_ids?: number[]; limit?: number; ext?: string; intl_titles?: IntlTitleMode }) =>
    request<TemplatePreview>("api/template/preview", { method: "POST", ...json(body) }),
  templateIntlExample: (body: { template: string; ext: string; intl_titles: IntlTitleMode }) =>
    request<{ tags: Tags; path: string | null }>("api/template/intl-example", { method: "POST", ...json(body) }),
  coverUrl: (albumId: number, size = 128) =>
    `api/albums/${albumId}/cover?size=${size}`,
  pictureUrl: (hash: string, size = 64) => `api/pictures/${hash}?size=${size}`,
  sourceImageUrl: (path: string, size = 128) =>
    `api/source-image?path=${encodeURIComponent(path)}&size=${size}`,

  // --- grid edits
  editTracks: (items: EditItem[], label?: Msg, workspace_id?: number) => {
    const afterNavigation = pendingHistory() === "navigate";
    return enqueueHistory("edit", (previous) => {
      const navigation_revision = afterNavigation ? previous?.changeset?.revision : undefined;
      return request<HistoryResult>("api/tracks/edit", {
        method: "POST", ...json({ items, label, workspace_id, navigation_revision }),
      });
    });
  },
  bulk: (action: BulkAction, track_ids: number[], params: Record<string, unknown>) =>
    writeHistory("api/tracks/bulk", { method: "POST", ...json({ action, track_ids, params }) }),
  bulkPreview: (action: BulkAction, track_ids: number[], params: Record<string, unknown>) =>
    request<{ preview: BulkPreview }>("api/tracks/bulk", {
      method: "POST",
      ...json({ action, track_ids, params, preview: true }),
    }).then((r) => r.preview),
  uploadPicture: async (file: File): Promise<UploadedPicture> => {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch("api/pictures/upload", { method: "POST", headers: apiHeaders(), body: fd });
    if (!res.ok) {
      const b = (await res.json().catch(() => ({}))) as { detail?: unknown };
      throw errorFromDetail(res.status, b.detail, res.statusText);
    }
    return (await res.json()) as UploadedPicture;
  },
  normalization: (id: number) => request<import("./normalization").AlbumContext>(`api/albums/${id}/normalization`),
  saveNormalization: (id: number, version: string, revision: string, decisions: string | null, includeRules: RuleMode = false) =>
    request<{ version: string }>(`api/albums/${id}/normalization`, { method: "PUT", ...json({ version, revision, decisions, include_rules: includeRules }) }),
  genreSearch: (id: number, revision: string, include_rules: RuleMode, providers: import("./normalization").GenreProvider[], prefer_library: boolean) =>
    request<import("./normalization").GenreResults>(`api/albums/${id}/metadata-review/genres`, {
      method: "POST", ...json({ revision, include_rules, providers, prefer_library }),
    }),
  normalizationMatrix: (id: number, body: import("./normalization").Decision, signal: AbortSignal) =>
    request<import("./normalization").Matrix>(`api/albums/${id}/metadata-review/preview`, { method: "POST", ...json({ ...body, matrix: true }), signal }),
  albumCredits: (albumId: number, includeRules: RuleMode = false, signal?: AbortSignal) => request<AlbumCredits>(`api/albums/${albumId}/metadata-review/credits${includeRules ? `?include_rules=${includeRules}` : ""}`, { signal }),
  importPicture: (path: string, sha256?: string) =>
    request<UploadedPicture>("api/pictures/import", { method: "POST", ...json({ path, sha256 }) }),
  metadataPreview: (albumId: number, body: ReviewCommit, signal: AbortSignal) =>
    request<IntlExportProjection & { fronts: number; rows: { track_id: number; position: number; tag: string; before: string[]; draft: string[]; rules: string[] }[] }>(
      `api/albums/${albumId}/metadata-review/preview`, { method: "POST", ...json(body), signal }),
  metadataApply: (albumId: number, body: ReviewCommit) =>
    writeHistory<HistoryResult & { tags_written: number }>(`api/albums/${albumId}/metadata-review/apply`, { method: "POST", ...json(body) }),
  coverSearch: (albumId: number, q: string, release = "", includeRules: RuleMode = false) =>
    request<CoverSearchResult>(`api/albums/${albumId}/cover-search?q=${encodeURIComponent(q)}${release ? `&release=${encodeURIComponent(release)}` : ""}${includeRules ? `&include_rules=${includeRules}` : ""}`),
  prepareCover: (album: number, id: string, signal: AbortSignal) =>
    request<PreparedCover>(`api/albums/${album}/cover-search/candidates/${encodeURIComponent(id)}/prepare`, { method: "POST", signal }),
  preparedUrl: (album: number, id: string, sha256: string, preview = false) =>
    `api/albums/${album}/cover-search/candidates/${encodeURIComponent(id)}/image?sha256=${sha256}&preview=${preview}`,
  pinCover: (album: number, id: string, hash = "") =>
    request(`api/albums/${album}/cover-search/candidates/${encodeURIComponent(id)}/pin?sha256=${hash}`, { method: "POST" }),
  coverProbe: (items: { provider: string; full_url: string }[]) =>
    request<{ results: CoverProbe[] }>("api/cover-search/probe", { method: "POST", ...json({ items }) }),
  intlTitles: (albumId: number, q: string, release: string, includeRules: RuleMode = false, signal?: AbortSignal, selectedOnly = false, store?: string) =>
    request<IntlTitles>(`api/albums/${albumId}/intl-titles?q=${encodeURIComponent(q)}&release=${encodeURIComponent(release)}${store ? "&store=" + encodeURIComponent(store) : ""}${selectedOnly ? "&selected_only=true" : ""}${includeRules ? `&include_rules=${includeRules}` : ""}`, { signal }),
  intlExportPreview: (albumId: number, body: IntlExportPreviewRequest, signal: AbortSignal) =>
    request<IntlExportProjection>(`api/albums/${albumId}/intl-titles/export-preview`, { method: "POST", ...json(body), signal }),
  intlApply: (albumId: number, edits: (IntlEdit | IntlCreditEdit)[]) =>
    writeHistory<HistoryResult & { tags_written: number }>(`api/albums/${albumId}/intl-titles/apply`, { method: "POST", ...json({ edits }) }),
  onlineFill: (albumId: number, q: string, release: string, mode: "fill" | "validate" | "edition" = "fill", includeRules: RuleMode = false,
    signal?: AbortSignal, { selectedOnly, store, refresh }: { selectedOnly?: boolean; store?: string; refresh?: boolean } = {}) =>
    request<OnlineFill>(`api/albums/${albumId}/online-fill?q=${encodeURIComponent(q)}&release=${encodeURIComponent(release)}&mode=${mode}${store ? "&store=" + encodeURIComponent(store) : ""}${selectedOnly ? "&selected_only=true" : ""}${includeRules ? `&include_rules=${includeRules}` : ""}${refresh ? "&refresh=true" : ""}`, { signal, cache: "no-store" }),
  editionEvidence: (albumId: number, release: string, store?: string, includeRules: RuleMode = false) =>
    request<EditionEvidence>(`api/albums/${albumId}/edition-evidence?${new URLSearchParams({ release, ...(store ? { store } : {}) })}${includeRules ? `&include_rules=${includeRules}` : ""}`),
  onlineFillApply: (albumId: number, edits: OnlineFillEdit[], release?: string) =>
    writeHistory<HistoryResult & { tags_written: number; skipped: number }>(`api/albums/${albumId}/online-fill/apply`, { method: "POST", ...json({ edits, release }) }),
  bulkFill: () => request<BulkFillState>("api/online-fill/job"),
  bulkFillStart: (b: { tags: string[] | null; album_ids?: number[] | null }) =>
    request<{ started: boolean; total: number }>("api/online-fill/job", { method: "POST", ...json(b) }),
  bulkFillCancel: () => request<unknown>("api/online-fill/job/cancel", { method: "POST" }),
  bulkFillApply: (edits: BulkFillEdit[]) =>
    writeHistory<HistoryResult & { tags_written: number; skipped: number }>("api/online-fill/job/apply", { method: "POST", ...json({ edits }) }),
  coverSearchApply: (albumId: number, body: NonNullable<ReviewCommit["cover"]>) =>
    writeHistory<HistoryResult & { picture: UploadedPicture }>(`api/albums/${albumId}/cover-search/apply`, { method: "POST", ...json(body) }),
  albumImages: (albumId: number) => request<FolderImage[]>(`api/albums/${albumId}/images`),
  editPictures: (body: {
    track_ids: number[];
    action: PictureAction;
    hash?: string;
    pic_type?: number;
    whole_album?: boolean;
  }) => writeHistory("api/tracks/pictures", { method: "POST", ...json(body) }),
  /** crop a cover to a square into a new picture (DESIGN 17.7); no box = the largest centred square */
  cropPictures: (body: {
    track_ids: number[];
    hash?: string;
    x?: number;
    y?: number;
    size?: number;
    resize?: number;
    whole_album?: boolean;
  }) => writeHistory<HistoryResult & { picture: UploadedPicture | null }>("api/tracks/pictures/crop", { method: "POST", ...json(body) }),
  mergeAlbums: (album_ids: number[], target_id: number) =>
    writeHistory("api/albums/merge", { method: "POST", ...json({ album_ids, target_id }) }),
  moveTracks: (track_ids: number[], target_album_id: number | null) =>
    writeHistory("api/tracks/move", { method: "POST", ...json({ track_ids, target_album_id }) }),
  previewAlbumGrouping: (mode: AlbumGroupingMode) =>
    request<AlbumGroupingPreview>("api/workspace/grouping/preview", { method: "POST", ...json({ mode }) }),
  applyAlbumGrouping: (mode: AlbumGroupingMode, token: string) =>
    writeHistory("api/workspace/grouping", { method: "POST", ...json({ mode, token }) }),
  restoreTracks: (track_ids: number[]) =>
    writeHistory("api/workspace/restore", { method: "POST", ...json({ track_ids }) }),

  // --- export
  encoderProfiles: () => request<EncoderProfile[]>("api/encoder-profiles"),
  createEncoderProfile: (b: EncoderProfileInput) =>
    request<EncoderProfile>("api/encoder-profiles", { method: "POST", ...json(b) }),
  updateEncoderProfile: (id: number, b: EncoderProfileInput) =>
    request<EncoderProfile>(`api/encoder-profiles/${id}`, { method: "PUT", ...json(b) }),
  duplicateEncoderProfile: (id: number) =>
    request<EncoderProfile>(`api/encoder-profiles/${id}/duplicate`, { method: "POST" }),
  deleteEncoderProfile: (id: number) => request<void>(`api/encoder-profiles/${id}`, { method: "DELETE" }),
  exportProfiles: () => request<ExportProfile[]>("api/export-profiles"),
  createExportProfile: (b: ExportProfileCreate) =>
    request<ExportProfile>("api/export-profiles", { method: "POST", ...json(b) }),
  updateExportProfile: (id: number, b: ExportProfileInput) =>
    request<ExportProfile>(`api/export-profiles/${id}`, { method: "PUT", ...json(b) }),
  duplicateExportProfile: (id: number) =>
    request<ExportProfile>(`api/export-profiles/${id}/duplicate`, { method: "POST" }),
  deleteExportProfile: (id: number) =>
    request<{ auto_disabled: string[] }>(`api/export-profiles/${id}`, { method: "DELETE" }),
  exportFolders: (path: string, kind: "export" | "archive" | "reference" | "check" | "player" = "export") =>
    request<FolderListing>(`api/export/folders?path=${encodeURIComponent(path)}&kind=${kind}`),
  createExportFolder: (parent: string, name: string, kind: "export" | "archive" | "check" = "export") =>
    request<{ path: string; name: string }>("api/export/folders", { method: "POST", ...json({ parent, name, kind }) }),
  exportSettings: () => request<ExportSettings>("api/settings/export"),
  putExportSettings: (b: { dots_only?: string; strip_trailing_dots?: boolean; collapse_spaces?: boolean; replacements?: Record<string, string>; auto_analyze?: boolean }) =>
    request<ExportSettings>("api/settings/export", { method: "PUT", ...json(b) }),
  checkFanart: (key?: string) =>
    request<{ status: "absent" | "valid" | "invalid" | "unavailable" }>("api/settings/general/test-fanart", { method: "POST", ...json({ key }) }),
  eqPresets: () => request<PresetCollection>("api/settings/eq-presets"),
  saveEqPresets: (value: PresetCollection) =>
    request<PresetCollection>("api/settings/eq-presets", { method: "PUT", ...json(value) }),
  generalSettings: () => request<GeneralSettings>("api/settings/general"),
  putGeneralSettings: (b: {
    disc_regex?: string;
    cover_names?: string[];
    auto_analyze?: boolean;
    itunes_metadata?: boolean;
    itunes_covers?: boolean;
    accuraterip_enabled?: boolean;
    dsd_rate?: string;
    review_retention_minutes?: number;
    max_encoders?: number;
    cover_min_side?: number;
    archive_dir?: string;
    archive_rules?: { source: string; destination: string; keep_from: ArchiveKeepFrom }[];
    purchases_interval_min?: number;
    history_retention_days?: number;
    detect_threshold?: number;
    detect_margin?: number;
    intl_format?: string;
    intl_import_mode?: IntlImportMode;
    edition_markets?: GeneralSettings["edition_markets"];
    edition_suffixes?: string[];
    edition_duration_percent?: number;
    intl_preference?: IntlPreference;
    album_fields?: string[];
    date_precision?: string;
    tag_schema?: { required: string[]; recommended: string[]; keep?: string[]; album?: string[] };
    fanart_api_key?: string;
    discogs_token?: string;
  }) =>
    request<GeneralSettings>("api/settings/general", { method: "PUT", ...json(b) }),
  backup: () => request<BackupView>("api/backup"),
  putBackupSettings: (b: { backup_enabled?: boolean; backup_time?: string; backup_keep?: number; backup_include_secrets?: boolean }) =>
    request<BackupView>("api/backup/settings", { method: "PUT", ...json(b) }),
  runBackup: () => request<BackupView>("api/backup/run", { method: "POST" }),
  deleteBackup: (name: string) => request<void>(`api/backup/${name}`, { method: "DELETE" }),
  removeQueuedPurchases: (paths: string[]) =>
    request<PurchasesView>("api/purchases/queue", { method: "POST", ...json({ paths, action: "remove" }) }),
  purchaseReviewProgress: (id: string) => request<{
    done?: number; total?: number; completed: number; purchases: number; path?: string; purchase?: string; phase?: string;
  } | null>("api/purchases/review/" + id),
  stopPurchaseReview: (id: string) => request<{ cancelled: boolean }>("api/purchases/review/" + id + "/stop", { method: "POST" }),
  purchaseDiagnosis: (path: string) =>
    request<PurchaseDiagnosis | null>("api/purchases/diagnosis?" + new URLSearchParams({ path })),
  reviewPurchases: (id: string) => request<PurchasesView & {
    matches: Record<string, "full" | "partial" | "none">;
    issues?: Record<string, PurchaseReviewIssues>;
  }>(
    "api/purchases/review", { method: "POST", headers: { "X-Preview-Id": id } }),
  changePurchases: (paths: string[], state: PurchaseState, signatures?: Record<string, string>, matched?: string[], id?: string) =>
    request<PurchasesView & { updated: number; undo_token: string | null }>("api/purchases/state", {
      method: "POST", headers: id ? { "X-Preview-Id": id } : undefined, ...json({ paths, state, signatures, matched, undoable: true }),
    }),
  undoPurchases: (token: string) => request<PurchasesView>("api/purchases/undo", { method: "POST", ...json({ token }) }),
  purchaseState: (paths: string[], state: PurchaseState) => request<PurchasesView>("api/purchases/state", { method: "POST", ...json({ paths, state }) }),
  purchases: () => request<PurchasesView>("api/purchases"),
  purchaseCheck: () => request<{ phase: "sources" | "folders" | "catalog" | "albums"; done: number; total: number } | null>("api/purchases/check"),
  checkPurchases: () => request<PurchasesView>("api/purchases/check", { method: "POST" }),
  ignorePurchases: (paths: string[] | null) =>
    request<PurchasesView>("api/purchases/ignore", { method: "POST", ...json({ paths }) }),
  notifications: () => request<NotificationsView>("api/notifications"),
  setNotificationLanguage: (language: "it" | "en") =>
    request<{ language: string }>("api/notifications/language", { method: "PUT", ...json({ language }) }),
  createNotification: (b: NotificationInput) =>
    request<NotificationTarget>("api/notifications", { method: "POST", ...json(b) }),
  updateNotification: (id: number, b: NotificationInput) =>
    request<NotificationTarget>(`api/notifications/${id}`, { method: "PUT", ...json(b) }),
  deleteNotification: (id: number) => request<void>(`api/notifications/${id}`, { method: "DELETE" }),
  testNotification: (id: number) =>
    request<{ ok: boolean; message: MsgText; target: NotificationTarget | null }>(
      `api/notifications/${id}/test`,
      { method: "POST" },
    ),
  hooks: () => request<HooksView>("api/hooks"),
  saveHooks: (hooks: HookSettingInput[]) => request<HooksView>("api/hooks", { method: "PUT", ...json({ hooks }) }),
  mediaServers: () => request<MediaServersView>("api/media-servers"),
  createMediaServer: (b: MediaServerInput) => request<MediaServer>("api/media-servers", { method: "POST", ...json(b) }),
  updateMediaServer: (id: number, b: MediaServerInput) =>
    request<MediaServer>(`api/media-servers/${id}`, { method: "PUT", ...json(b) }),
  deleteMediaServer: (id: number) => request<void>(`api/media-servers/${id}`, { method: "DELETE" }),
  testMediaServer: (id: number) =>
    request<{ ok: boolean; message: MsgText; server: MediaServer | null }>(`api/media-servers/${id}/test`, { method: "POST" }),
  lastfm: () => request<LastfmState>("api/lastfm"),
  saveLastfmCredentials: (body: { api_key?: string; secret?: string }) =>
    request<LastfmState>("api/lastfm/credentials", { method: "PUT", ...json(body) }),
  connectLastfm: () => request<{ url: string }>("api/lastfm/connect", { method: "POST" }),
  completeLastfm: () => request<LastfmState>("api/lastfm/complete", { method: "POST" }),
  setLastfmEnabled: (enabled: boolean) => request<LastfmState>("api/lastfm/enabled", { method: "PUT", ...json({ enabled }) }),
  setLastfmSuggestions: (enabled: boolean) =>
    request<LastfmState>("api/lastfm/suggestions", { method: "PUT", ...json({ enabled }) }),
  disconnectLastfm: () => request<LastfmState>("api/lastfm", { method: "DELETE" }),
  subsonicSettings: () => request<SubsonicSettings>("api/subsonic"),
  setSubsonicEnabled: (enabled: boolean) => request<SubsonicSettings>("api/subsonic", { method: "PUT", ...json({ enabled }) }),
  createSubsonicDevice: (device: SubsonicDeviceInput) =>
    request<SubsonicCredentials>("api/subsonic/devices", { method: "POST", ...json(device) }),
  updateSubsonicDevice: (username: string, device: SubsonicDeviceInput) =>
    request<SubsonicDevice>(`api/subsonic/devices/${encodeURIComponent(username)}`, { method: "PUT", ...json(device) }),
  revokeSubsonicDevice: (username: string) =>
    request<{ ok: boolean }>(`api/subsonic/devices/${encodeURIComponent(username)}`, { method: "DELETE" }),
  testDiscRegex: (disc_regex: string, names: string[]) =>
    request<RegexTestResult>("api/settings/general/test-regex", { method: "POST", ...json({ disc_regex, names }) }),
  previewReset: () => request<ImportPreview & { token: string; devices: string[]; automatic: string[]; paths: string[] }>(
    "api/settings/reset/preview", { method: "POST" }),
  resetSettings: (token: string) => request<{ backup: string }>("api/settings/reset", { method: "POST", ...json({ token, confirm: true }) }),
  previewSettingsImport: (document: unknown, mode: ImportMode) =>
    request<ImportPreview>("api/settings/file/preview", { method: "POST", ...json({ document, mode }) }),
  importSettings: (document: unknown, mode: ImportMode) =>
    request<ImportPreview>("api/settings/file/import", { method: "POST", ...json({ document, mode }) }),
  fixAlbumArtist: (album_id: number) =>
    writeHistory("api/export/fix-albumartist", { method: "POST", ...json({ album_id }) }),
  checkUpdates: (kind: "integrity" | "analysis", ids: number[]) =>
    request<{
      albums: Record<number, { integrity?: AlbumIntegrity; analysis?: AlbumAnalysis }>;
      tracks: Record<number, { integrity?: TrackIntegrity; analysis?: TrackAnalysis }>;
    }>(
      `api/workspace/checks?kind=${kind}`, { method: "POST", ...json(ids) },
    ),
  integrity: () => request<IntegrityState>("api/integrity"),
  integrityCheck: (b: { all?: boolean; album_ids?: number[]; track_ids?: number[] }) =>
    request<{ queued: number; matched: number }>("api/integrity/check", { method: "POST", ...json(b) }),
  analysis: () => request<AnalysisState>("api/analysis"),
  ripNotes: (albumId: number, signal: AbortSignal) =>
    request<RipNotes>(`api/albums/${albumId}/rip-notes`, { signal }),
  accurateRipDisc: (albumId: number) => request<{ filename: string }>(`api/albums/${albumId}/accuraterip`),
  accurateRipCheck: (albumId: number, file: File) =>
    request<{ version: number | null; confidence: number[] }>(`api/albums/${albumId}/accuraterip`, {
      method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
    }),
  analysisRun: (b: { all?: boolean; album_ids?: number[]; track_ids?: number[]; force?: boolean }) =>
    request<{ queued: number; matched: number }>("api/analysis/run", { method: "POST", ...json(b) }),
  analysisCancel: () => request<unknown>("api/analysis/cancel", { method: "POST" }),
  lyrics: () => request<LyricsState>("api/lyrics/status"),
  lyricsFetch: (b: LyricsRequest) => request<{ started: boolean; total: number }>("api/lyrics/fetch", { method: "POST", ...json(b) }),
  lyricsCancel: () => request<unknown>("api/lyrics/cancel", { method: "POST" }),
  compareBrowse: (path: string, scope: "export" | "reference" = "export") =>
    request<CompareBrowse>(`api/compare/browse?path=${encodeURIComponent(path)}&scope=${scope}`),
  appConfig: () => request<AppConfig>("api/config"),
  compareState: () => request<CompareState>("api/compare/session"),
  compareTracks: () => request<CompareWsTrack[]>("api/compare/tracks"),
  compareAdd: (paths: string[]) =>
    request<{ added: number; skipped: { name: string; error: MsgText }[] }>("api/compare/session/references", { method: "POST", ...json({ paths }) }),
  compareUpload: async (file: File): Promise<{ added: number; errors: { name: string; error: MsgText }[] }> => {
    const fd = new FormData();
    fd.append("files", file, file.name);
    const res = await fetch("api/compare/session/references/upload", { method: "POST", headers: apiHeaders(), body: fd });
    const body = (await res.json().catch(() => ({}))) as { detail?: unknown; added?: number; errors?: { name: string; error: MsgText }[] };
    if (!res.ok) throw errorFromDetail(res.status, body.detail, res.statusText);
    return { added: body.added ?? 0, errors: body.errors ?? [] };
  },
  compareRemove: (id: string) => request<void>(`api/compare/session/references/${id}`, { method: "DELETE" }),
  compareMatch: (id: string, body: { track_id?: number | null; included?: boolean; clear?: boolean }) =>
    request<unknown>(`api/compare/session/references/${id}/match`, { method: "PUT", ...json(body) }),
  compareAudioMatch: () => request<unknown>("api/compare/session/match-audio", { method: "POST" }),
  compareRematch: () => request<unknown>("api/compare/session/rematch", { method: "POST" }),
  compareRun: (profile_id: number | null) => request<unknown>("api/compare/session/run", { method: "POST", ...json({ profile_id }) }),
  compareCancel: () => request<unknown>("api/compare/session/cancel", { method: "POST" }),
  compareDiscard: () => request<void>("api/compare/session", { method: "DELETE" }),
  compareReport: () => request<CompareReport>("api/compare/session/report"),
  compareReportDownloadUrl: "api/compare/session/report?download=1",
  compareCoverUrl: (id: string, side: "ref" | "ours") => `api/compare/session/references/${id}/cover?side=${side}&t=${Date.now() >> 14}`,
  libraryTrackLyrics: (id: number, signal?: AbortSignal) =>
    request<{ lyrics: string | null; synced_lyrics: string | null }>(`api/library/tracks/${id}/lyrics`, { signal }),
  trackAudioUrl: (trackId: number) => `api/tracks/${trackId}/audio`,
  spectrogramUrl: (trackId: number, w = 1000, h = 500) => `api/tracks/${trackId}/spectrogram?w=${w}&h=${h}`,
  integrityCancel: () => request<unknown>("api/integrity/cancel", { method: "POST" }),
  bandcampNotes: (album: number, url: string) =>
    request<{ source: string; text: string; title: string }>(`api/albums/${album}/liner-notes/bandcamp`, { method: "POST", ...json({ url }) }),
  linerNotes: (album: number) =>
    request<{ text: string; source: string; revision: string | null }>(`api/albums/${album}/liner-notes`),
  saveLinerNotes: ({ album, ...body }: { album: number; text: string; source: string; revision: string | null }) =>
    request<{ saved: boolean }>(`api/albums/${album}/liner-notes`, { method: "PUT", ...json(body) }),
  exportPlan: (b: ExportPlanInput, key?: string) =>
    request<ExportPlan>("api/export/plan", { method: "POST", ...json(b), headers: key ? { "X-Preview-Id": key } : undefined }),
  exportPlanTags: (b: ExportPlanInput & { token: string; track_id: number; destination: Destination }, signal?: AbortSignal) =>
    request<ArtistOutput & { tags: Tags; gain_pending: boolean; scrobble: ScrobbleCheck; usb?: UsbPreview }>("api/export/plan/tags", { method: "POST", ...json(b), signal }),
  recoveryPreview: (id: number) => request<{
    confirmed: number; missing: Record<string, number>; conflicts: { destination: string; path: string }[];
    request: { profile_id: number; destinations: string[]; album_ids: number[]; force_tracks: number[]; album_folder_suffixes?: Record<number, string>; token: string; conflict: "skip"; recovery_run_id: number };
  }>(`api/export/runs/${id}/recovery`, { method: "POST" }),
  startExport: (b: ExportPlanInput & {
    recovery_run_id?: number;
    token: string;
    conflict: "skip" | "overwrite" | null;
  }) => request<ExportRun>("api/export/runs", { method: "POST", ...json(b) }),
  retryFailedExport: (id: number) => request<ExportRun>(`api/export/runs/${id}/retry`, { method: "POST" }),
  exportRuns: () => request<ExportRun[]>("api/export/runs"),
  exportRun: (id: number) => request<ExportRun>(`api/export/runs/${id}`),
  exportRunItems: (id: number, status?: string) =>
    request<{ total: number; items: RunItem[] }>(
      `api/export/runs/${id}/items?limit=500${status ? `&status=${status}` : ""}`,
    ),
  cancelExport: (id: number) => request<unknown>(`api/export/runs/${id}/cancel`, { method: "POST" }),
  cleanupPreview: (id: number, include_unverified: boolean, key: string, signal: AbortSignal) =>
    request<CleanupPreview>(`api/export/runs/${id}/cleanup?include_unverified=${include_unverified}`, {
      signal, headers: { "X-Preview-Id": key },
    }),
  previewProgress: (id: number, key: string) =>
    request<{ phase: string; done: number; total: number } | null>(`api/export/runs/${id}/cleanup/preview/${key}`),
  stopPreview: (id: number, key: string) =>
    request<{ cancelled: boolean }>(`api/export/runs/${id}/cleanup/preview/${key}/stop`, { method: "POST" }),
  exportHistory: () => request<{ runs: HistoryRunInfo[]; archive: ArchiveMoveInfo[] }>("api/export-history"),
  exportHistoryFiles: (id: number, offset = 0) =>
    request<{ total: number; files: HistoryFileInfo[] }>(`api/export-history/${id}/files?limit=200&offset=${offset}`),
  /** Verifica cartella (DESIGN 14.4) */
  playerCopyState: () => request<PlayerCopyState>("api/player-copy"),
  playerCopyCatalog: (folders: PlayerCopyFolders) =>
    request<PlayerCopyCatalog>("api/player-copy/catalog", { method: "POST", ...json(folders) }),
  playerCopyPreview: (folders: PlayerCopyRequest) =>
    request<PlayerCopyPreview>("api/player-copy/preview", { method: "POST", headers: { "X-Shared-Preview": "1" }, ...json(folders) }),
  playerCopyStart: (plan: PlayerCopyRequest & { token: string }) =>
    request<PlayerCopyState>("api/player-copy", { method: "POST", ...json(plan) }),
  playerCopyCancel: () => request<{ cancelling: boolean }>("api/player-copy/cancel", { method: "POST" }),
  auditSchedule: () => request<AuditPlan>("api/folder-check/schedule"),
  setAuditSchedule: (body: { days: number; path: string; duplicates: boolean }) =>
    request<AuditPlan>("api/folder-check/schedule", { method: "PUT", ...json(body) }),
  folderCheckState: () => request<FolderCheckState>("api/folder-check"),
  checkPolicy: (options: ConsistencyOptions) =>
    request<{ token: string; policy: CheckPolicy }>("api/folder-check/policy", { method: "POST", ...json(options) }),
  checkConsistency: (path: string, consistency_options: ConsistencyOptions, token: string) =>
    request("api/folder-check", { method: "POST", ...json({ path, consistency_options, token }) }),
  folderCheckStart: (path: string, duplicates = false) =>
    request<{ started: boolean; total: number }>("api/folder-check", { method: "POST", ...json({ path, duplicates }) }),
  folderCheckCancel: () => request<{ cancelling: boolean }>("api/folder-check/cancel", { method: "POST" }),
  folderCheckReport: () => request<FolderCheckReport | ConsistencyReport>("api/folder-check/report"),
  /** Applica struttura (DESIGN 14.7) */
  restructureState: () => request<RestructureState>("api/restructure"),
  restructureTemplateCheck: (template: string) =>
    request<{ ok: boolean; error: { message: MsgText; position: number } | null }>("api/restructure/template-check", { method: "POST", ...json({ template }) }),
  /** starts the scan job; the plan is fetched with restructurePlan() when it is done */
  restructurePreview: (b: RestructureRequest) => request<{ started: boolean }>("api/restructure/preview", { method: "POST", ...json(b) }),
  restructurePlan: () => request<RestructurePreview>("api/restructure/preview"),
  restructureStart: (b: RestructureRequest & { token: string; files?: string[]; items?: string[] }) =>
    request<{ started: boolean; total: number }>("api/restructure", { method: "POST", ...json(b) }),
  restructureCancel: () => request<{ cancelling: boolean }>("api/restructure/cancel", { method: "POST" }),
  restructureReport: () => request<RestructureReport>("api/restructure/report"),
  /** Controllo delle destinazioni (DESIGN 14.3) */
  destCheck: () => request<DestCheckState>("api/destination-check"),
  destCheckEnsure: (profile_id: number, destinations: string[]) =>
    request<DestCheckState & { started: boolean }>("api/destination-check", { method: "POST", ...json({ profile_id, destinations }) }),
  destCheckCancel: () => request<{ cancelling: boolean }>("api/destination-check/cancel", { method: "POST" }),
  forgetHistoryRun: (id: number) => request<unknown>(`api/export-history/${id}`, { method: "DELETE" }),
  forgetHistoryAll: () => request<unknown>("api/export-history", { method: "DELETE" }),
  archivePreview: (id: number, include_unverified: boolean, groups: ArchiveGroupChoice[], archive_only_album_ids: number[], copy_only: boolean, key: string, base: string, signal: AbortSignal) =>
    request<ArchivePreview>(`api/export/runs/${id}/cleanup/archive-preview`, {
      signal, headers: { "X-Preview-Id": key, "X-Preview-Base": base },
      method: "POST",
      ...json({ include_unverified, groups, archive_only_album_ids, copy_only }),
    }),
  cleanup: (
    id: number,
    mode: "keep" | "archive" | "delete",
    opts: {
      confirm_count?: number;
      delete_token?: string;
      include_unverified?: boolean;
      allow_delete_without_flac?: boolean;
      discard_album_ids?: number[];
      archive?: {
        groups: ArchiveGroupChoice[];
        policy: ConflictPolicy;
        confirm_overwrite: boolean;
        token: string;
        archive_only_album_ids?: number[];
        copy_only: boolean;
      };
    } = {},
  ) => request<CleanupJobState>(`api/export/runs/${id}/cleanup`, { method: "POST", ...json({ mode, ...opts }) }),
  stopCleanupVerification: (id: number) =>
    request<{ cancelled: boolean }>(`api/export/runs/${id}/cleanup/cancel`, { method: "POST" }),
  cleanupJob: () => request<CleanupJobState>("api/export/cleanup-job"),
};

type AuditPlan = { days: 0; last?: never } | {
  days: 1 | 7;
  path: string;
  due: string;
  duplicates: boolean;
  last?: { time: string } & (
    { status: "done"; files: number; errors: number; warnings: number } |
    { status: "started" | "cancelled" | "failed" | "empty" | "unavailable" }
  );
};

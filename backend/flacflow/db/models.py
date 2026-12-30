"""SQLModel tables.

Tags are stored as JSON ``{key: [values...]}``; pictures as JSON lists of refs
``{"hash", "type", "description"}`` pointing into the ``picture`` table / blob store.
Each track has both an ``original_*`` snapshot (immutable) and ``current_*`` state (overlay).
"""

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Column, Index, String, UniqueConstraint, text
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel

from ..i18n import Msg, is_msg


class MsgText(TypeDecorator):  # type: ignore[type-arg]
    """A text column that may hold a message (DESIGN 15.3): stored as ``{"code", "params"}`` JSON text and read
    back as a :class:`Msg`; a plain text written by an earlier version is read back unchanged. Same column
    type as before (VARCHAR), so no migration is needed."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if isinstance(value, dict):
            return json.dumps(value, ensure_ascii=False)
        return value

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        if isinstance(value, str) and value.startswith('{"code"'):
            try:
                data = json.loads(value)
            except ValueError:
                return value
            if is_msg(data):
                return Msg(data["code"], **data["params"])
        return value


def msg_column() -> Column:  # type: ignore[type-arg]
    return Column(MsgText, nullable=True)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Workspace(SQLModel, table=True):
    # AUTOINCREMENT: an id is never reused after the workspace is closed, so a stale background
    # job can never write into a newer workspace
    __table_args__ = {"sqlite_autoincrement": True}

    id: int | None = Field(default=None, primary_key=True)
    root_rel: str  # relative to FLACFLOW_SOURCE ('' = the source root itself)
    mounts: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    source_roots: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    name: str
    status: str = "loading"  # loading | loaded | error
    error: Any = Field(default=None, sa_column=msg_column())
    warnings: list[Any] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow)
    loaded_at: datetime | None = None
    track_count: int = 0
    album_count: int = 0
    # seq of the last *applied* changeset (0 = nothing applied): linear undo/redo pointer
    undo_cursor: int = 0
    intl_import_status: str = "done"  # pending | skipped | done
    version_review: dict[str, list[Any]] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    # ZIP import (DESIGN 13.2): the workspace works on an extracted copy in the staging area;
    # root_rel is then the ZIP's path and zip_size/zip_mtime_ns its identity at opening time
    source_kind: str = "folder"  # folder | zip
    staging_dir: str | None = None
    zip_size: int | None = None
    zip_sha256: str | None = None
    zip_mtime_ns: int | None = Field(default=None, sa_type=BigInteger)
    # internal workspace of an automatic job (DESIGN 14.11): invisible to the user's API
    automatic: bool = False


class Album(SQLModel, table=True):
    __table_args__ = {"sqlite_autoincrement": True}  # stale clients must never target a later workspace
    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(foreign_key="workspace.id", index=True)
    folder_rel: str  # relative to FLACFLOW_SOURCE
    position: int = 0
    purchase_choice: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    normalization_draft: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    liner_notes: dict[str, str] | None = Field(default=None, sa_column=Column(JSON))
    cover_file: str | None = None  # folder image (cover.jpg...) relative to FLACFLOW_SOURCE
    provider_id: int | None = Field(default=None, foreign_key="provider.id")
    # why the provider was assigned automatically (DESIGN 14.10); None = chosen by the user
    provider_reason: Any = Field(default=None, sa_column=msg_column())


class Picture(SQLModel, table=True):
    hash: str = Field(primary_key=True)  # sha256 of the bytes; blob at pictures/<hash>.<ext>
    mime: str
    ext: str
    width: int = 0
    height: int = 0
    size: int = 0


class Track(SQLModel, table=True):
    __table_args__ = {"sqlite_autoincrement": True}  # stale clients must never target a later workspace
    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(foreign_key="workspace.id", index=True)
    album_id: int = Field(foreign_key="album.id", index=True)
    position: int = 0
    rel_path: str  # relative to FLACFLOW_SOURCE
    size: int
    mtime_ns: int
    disc_folder: str | None = None  # name of the disc-like parent folder, if any
    suggested_disc: int | None = None  # proposed DISCNUMBER from the folder name
    sample_rate: int = 0
    bit_depth: int = 0
    channels: int = 0
    duration: float = 0.0
    original_tags: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    current_tags: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    original_pictures: list[Any] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    current_pictures: list[Any] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    # integrity check cache (DESIGN 12.1): valid only for the size/mtime recorded here
    integrity_status: str = "pending"  # pending | running | ok | corrupt | unverifiable | error
    integrity_message: Any = Field(default=None, sa_column=msg_column())
    integrity_size: int | None = None
    integrity_mtime_ns: int | None = Field(default=None, sa_type=BigInteger)
    integrity_checked_at: datetime | None = None
    # spectral analysis cache (DESIGN 12.2): valid only for the size/mtime recorded here
    analysis_status: str = "pending"  # pending | running | done | error
    analysis_data: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    analysis_message: Any = Field(default=None, sa_column=msg_column())
    analysis_size: int | None = None
    analysis_mtime_ns: int | None = Field(default=None, sa_type=BigInteger)
    analysis_checked_at: datetime | None = None
    # STREAMINFO audio MD5 (hex) for the destination check (DESIGN 14.3): None = not read yet,
    # "" = the source has no MD5 (all zero)
    audio_md5: str | None = None
    # other lossless/DSD sources (DESIGN 17.2): ``rel_path`` stays the original file; the FLAC the
    # workspace works on lives in the staging area (``staged_path``, absolute). ``src_format`` is
    # None for a plain FLAC, else ALAC | WAV | AIFF | DSD64 | DSD128...; ``conversion`` holds the
    # details (kind, note, rates) for the album view and the manifest
    src_format: str | None = None
    staged_path: str | None = None
    conversion: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    # lossy sources (DESIGN 18.15): MP3 / AAC / Opus / Vorbis files are loaded as they are (no staging copy) and
    # never re-encoded. ``codec`` is mp3 | aac | opus | vorbis, ``bitrate`` the average in kbps, ``bitrate_mode``
    # cbr | vbr | abr (None when unknown) and ``vbr_quality`` the LAME -V preset of an MP3 when its header says it
    lossy: bool = False
    codec: str | None = None
    bitrate: int | None = None
    bitrate_mode: str | None = None
    vbr_quality: int | None = None


class Changeset(SQLModel, table=True):
    __table_args__ = (Index("ix_changeset_ws_seq", "workspace_id", "seq", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(foreign_key="workspace.id", index=True)
    seq: int  # 1-based position in the linear history
    label: Any = Field(sa_column=Column(MsgText, nullable=False))
    review: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    kind: str = "edit"  # Edit category, e.g. edit, restore or rule.
    created_at: datetime = Field(default_factory=utcnow)


class Change(SQLModel, table=True):
    """Per-track before/after. ``before``/``after`` hold the changed facets only:
    ``{"tags": {...}}`` and/or ``{"pictures": [...]}``."""

    id: int | None = Field(default=None, primary_key=True)
    changeset_id: int = Field(foreign_key="changeset.id", index=True)
    track_id: int = Field(foreign_key="track.id", index=True)
    before: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    after: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))


class Provider(SQLModel, table=True):
    """A store/source (OTOTOY, Bandcamp...) owning an ordered pipeline of rules."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    use_common: bool = True
    # detection hints (DESIGN 14.10): {"tags": [{"key", "regex"}], "file_regex", "folder_regex", "zip_regex"}
    hints: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    position: int = 0
    # automatic mode (DESIGN 14.11): {"enabled", "allow_warnings", "export_profile_id", "cleanup"}
    auto: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))


class Rule(SQLModel, table=True):
    """A pipeline step. ``provider_id`` NULL + ``pipeline == 'common'`` = the Common pipeline."""

    id: int | None = Field(default=None, primary_key=True)
    provider_id: int | None = Field(default=None, foreign_key="provider.id", index=True)
    pipeline: str = "provider"  # provider | common
    position: int = 0
    type: str
    params: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    enabled: bool = True


class AppSetting(SQLModel, table=True):
    """Small key/value store for global settings (sanitization table, general options...)."""

    key: str = Field(primary_key=True)
    value: Any = Field(default=None, sa_column=Column(JSON, nullable=True))


class EncoderProfile(SQLModel, table=True):
    """MP3 encoder profile (DESIGN 6.3), translated into ``lame`` arguments."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    mode: str = "vbr"  # vbr | cbr | abr
    vbr_quality: int = 0  # lame -V 0..9 (vbr)
    min_bitrate: int = 64  # -b (vbr)
    max_bitrate: int = 320  # -B (vbr)
    bitrate: int = 320  # cbr / abr
    crc: bool = False
    id3_version: str = "2.4"  # 2.3 | 2.4
    id3v1: bool = False


class ExportProfile(SQLModel, table=True):
    """Per-destination options live in JSON blobs (``flac`` / ``mp3`` / ``opus``), validated by
    ``core.export.profiles``. ``opus`` is the optional third destination (Opus or AAC, 13.11)."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    position: int = 0
    flac: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    mp3: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    opus: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    # fourth destination, FLAC capped in rate / depth (14.8); {} = all defaults, disabled
    flac_lite: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))


class ExportRun(SQLModel, table=True):
    __table_args__ = {"sqlite_autoincrement": True}

    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int  # plain int on purpose: rows go away together with the workspace
    recovery_inputs: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    profile_name: str = ""
    destinations: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    policy: str = "skip"  # skip | overwrite (what to do with existing files)
    status: str = "running"  # running | done | cancelled | error | interrupted
    error: Any = Field(default=None, sa_column=msg_column())
    created_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    cleanup: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    # ReplayGain stage report (DESIGN 12.3): per-album gains and warnings
    replaygain_report: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    # the persistent history run this export wrote into (DESIGN 12.7 links archive moves to it)
    hist_run_id: int | None = None
    # media server scans asked after the run finished (DESIGN 14.9): {"servers": [...], "at": ...}
    media_report: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    # tracks whose missing STREAMINFO MD5 was computed by a lossless re-encode (FLAC destinations)
    md5_filled: int = 0
    # scripts run after the export (DESIGN 17.10): {"hooks": [{script, status, exit_code, ...}], "at"}
    hook_report: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))


class ExportItem(SQLModel, table=True):
    __table_args__ = (Index("ix_exportitem_run_status", "run_id", "status"),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="exportrun.id", index=True)
    album_id: int | None = None
    album_name: str = ""
    track_id: int | None = None  # None for cover.jpg items
    kind: str = "track"  # track | cover | extra | manifest | playlist | checksum
    destination: str  # flac | mp3 | opus | flac_lite
    src_rel: str = ""
    path: str = ""  # relative to the destination base path
    base_path: str = ""  # absolute destination base path used by the run ("" = legacy root)
    # pending | running | written | verified | verify_failed | skipped | error | cancelled
    status: str = "pending"
    message: Any = Field(default=None, sa_column=msg_column())
    # state captured when the run started (track items): lets cleanup detect later edits
    output_sha256: str | None = None
    source_sha256: str | None = None
    track_digest: str | None = None
    src_size: int | None = None
    src_mtime_ns: int | None = Field(default=None, sa_type=BigInteger)
    # export of a track whose integrity check failed, explicitly accepted by the user
    forced: bool = False
    # post-export verification was enabled for this destination when the run started
    verify_enabled: bool = False


class HistoryRun(SQLModel, table=True):
    """Export history (DESIGN 12.5, 14.5): informational only, nothing reads it to decide anything.
    It survives workspace close and cleanup, so it has no foreign key to the workspace tables."""

    __table_args__ = {"sqlite_autoincrement": True}

    id: int | None = Field(default=None, primary_key=True)
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    workspace_rel: str = ""  # workspace folder, relative to the source root
    profile_name: Any = Field(default="", sa_column=Column(MsgText, nullable=False, default=""))
    destinations: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # produced by the automatic mode (DESIGN 14.11); ``auto_outcome`` is the informational result
    automatic: bool = False
    auto_outcome: Any = Field(default=None, sa_column=msg_column())


class HistoryFile(SQLModel, table=True):
    """One file written by FlacFlow and (when verification was on) verified."""

    __table_args__ = (Index("ix_historyfile_dest_path", "destination", "dest_path"),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="historyrun.id", index=True)
    kind: str = "track"  # track | cover | extra | manifest | playlist | checksum
    destination: str  # flac | mp3 | opus | flac_lite
    dest_path: str  # absolute container path of the file (DESIGN 12.6)
    base_path: str = ""  # absolute base path it was written under: deletion/pruning never go above
    size: int = 0
    mtime_ns: int = Field(default=0, sa_type=BigInteger)
    sha256: str = ""
    src_rel: str = Field(default="", index=True)  # source track, relative to the source root
    src_size: int = 0
    src_md5: str | None = Field(default=None, index=True)  # STREAMINFO audio MD5 (hex), None if 0
    album_folder_rel: str = Field(default="", index=True)
    album_title: str = ""
    album_artist: str = ""
    status: str = "verified"  # verified | written (verification disabled)
    removed_at: datetime | None = None
    removed_reason: Any = Field(default=None, sa_column=msg_column())


class ArchiveMove(SQLModel, table=True):
    """An original archived by a cleanup (DESIGN 12.7). Persistent like the history
    (no foreign key to the workspace tables): ``src_rel`` is where it was, relative to the source
    root; ``archived_path`` where it is now (absolute container path), ``archive_rel`` the same
    relative to the archive folder of that time, which is what a mounted archive looks like when
    it is later opened as a source."""

    __table_args__ = {"sqlite_autoincrement": True}

    id: int | None = Field(default=None, primary_key=True)
    moved_at: datetime = Field(default_factory=utcnow)
    export_run_id: int | None = None
    history_run_id: int | None = Field(default=None, index=True)
    workspace_rel: str = ""
    src_rel: str = Field(default="", index=True)
    is_dir: bool = True
    archived_path: str = ""
    archive_dir: str = ""
    archive_rel: str = Field(default="", index=True)
    files: int = 0
    archive_only: bool = False
    copy_only: bool = False


class FindingDismissal(SQLModel, table=True):
    """A finding the user chose to keep as is (DESIGN 18.9). Stateless like the rest of the workspace: it is
    removed with the workspace (close) and by a cleanup; ``workspace_id`` and ``album_id`` are plain ints on
    purpose (no foreign keys: the rows go away with the workspace, not through the album)."""

    __table_args__ = (Index("ix_findingdismissal_album_key", "album_id", "key", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(index=True)
    album_id: int
    key: str
    created_at: datetime = Field(default_factory=utcnow)


class AlbumRelease(SQLModel, table=True):
    """The online release the user confirmed or picked for an album (DESIGN 18.19): ``release`` is ``<source>:<id>``.
    Stateless like FindingDismissal: removed with the workspace (close) and plain ints, no foreign keys."""

    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(index=True)
    album_id: int = Field(index=True, unique=True)
    release: str
    created_at: datetime = Field(default_factory=utcnow)


class ReplayGainCache(SQLModel, table=True):
    """Loudness measurements (DESIGN 12.3). The key embeds the source identity (path, size, mtime;
    for albums the sorted set of those plus the concat format), so a changed file simply misses."""

    key: str = Field(primary_key=True)
    kind: str  # track | album
    data: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow)


class NotificationTarget(SQLModel, table=True):
    """A notification destination (DESIGN 13.6). ``config`` holds the provider settings, tokens
    and header values included (never returned by the API)."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    kind: str = "ntfy"  # ntfy | gotify | webhook
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    events: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    position: int = 0
    last_at: datetime | None = None
    last_ok: bool | None = None
    last_message: Any = Field(default=None, sa_column=msg_column())


class MediaServer(SQLModel, table=True):
    """A media server asked to rescan after a successful export (DESIGN 14.9). ``config`` holds
    the connection settings, credentials included (never returned by the API)."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    kind: str = "navidrome"  # navidrome | jellyfin | plex
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    destinations: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    path_map: list[Any] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    timeout: int = 10  # seconds per request
    position: int = 0
    last_at: datetime | None = None
    last_ok: bool | None = None
    last_message: Any = Field(default=None, sa_column=msg_column())


class PlayerCopyRecord(SQLModel, table=True):
    """Fingerprint of a file whose published player copy was verified."""

    device_id: str = Field(primary_key=True)
    source_root: str = Field(primary_key=True)
    rel_path: str = Field(primary_key=True)
    sha256: str
    source_stat: str


class LibraryFolder(SQLModel, table=True):
    __table_args__ = {"sqlite_autoincrement": True}

    id: int | None = Field(default=None, primary_key=True)
    path: str = Field(unique=True)
    kind: str  # export | reference
    scanned_at: str | None = None  # ISO UTC, set only after a successful scan
    identity: str | None = None
    album_count: int = 0
    track_count: int = 0


class LibraryAlbum(SQLModel, table=True):
    __table_args__ = (
        Index("ix_libraryalbum_folder_key", "folder_id", "key", unique=True),
        Index("ix_libraryalbum_order", "artist_key", "title_key", "id"),
        {"sqlite_autoincrement": True},
    )

    id: int | None = Field(default=None, primary_key=True)
    folder_id: int = Field(foreign_key="libraryfolder.id", ondelete="CASCADE")
    key: str
    folder: str
    artist: str = ""
    title: str
    artist_key: str = ""
    title_key: str
    metadata_key: str | None = Field(default=None, index=True)
    family_key: str | None = Field(default=None, index=True)
    barcode_key: str | None = Field(default=None, index=True)
    discogs_id: str | None = Field(default=None, index=True)
    edition_tag: str | None = None
    release_id: str | None = Field(default=None, index=True)
    release_group_id: str | None = Field(default=None, index=True)
    edition: str | None = None
    provider: str | None = None
    source: str | None = None
    search_text: str
    track_count: int
    formats: list[str] = Field(sa_column=Column(JSON, nullable=False))
    first_indexed_at: int | None = Field(default=None, sa_type=BigInteger, index=True)
    sample_path: str
    sample_signature: str
    cover_path: str | None = None
    cover_audio: str | None = None


class LibraryTrack(SQLModel, table=True):
    __table_args__ = {"sqlite_autoincrement": True}

    id: int | None = Field(default=None, primary_key=True)
    album_id: int = Field(foreign_key="libraryalbum.id", ondelete="CASCADE", index=True)
    path: str = Field(unique=True)
    content_sha256: str | None = None
    signature: str  # device, inode, size, and change times of the indexed file
    title: str
    artist: str = ""
    disc: int | None = None
    track: int | None = None
    format: str
    duration: float
    sample_rate: int | None = None
    channels: int | None = None
    size: int
    audio_key: str | None = Field(default=None, index=True)
    embedded_cover: bool = False
    album_tags: dict[str, list[str]] = Field(sa_column=Column(JSON, nullable=False))

    bit_depth: int | None = None
    header_revision: int = 0
    bitrate: int | None = None  # kb/s. Zero if not reported, null until the first header refresh.
    bitrate_mode: str | None = None
    browse_tags: dict[str, list[str]] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True)))
    search_text: str = ""


class LibraryTrackValue(SQLModel, table=True):
    __table_args__ = (Index("ix_librarytrackvalue_lookup", "field", "key", "track_id"),)

    track_id: int = Field(primary_key=True, foreign_key="librarytrack.id", ondelete="CASCADE")
    field: str = Field(primary_key=True)
    key: str = Field(primary_key=True)
    value: str


class LibraryListeningOptions(SQLModel, table=True):
    id: int = Field(default=1, primary_key=True)
    enabled: bool = False
    retention_days: int = 0  # No automatic expiry. Recording still requires opt-in.
    generation: int = 0
    started_at: int | None = Field(default=None, sa_type=BigInteger)
    accept_since: int = Field(default=0, sa_type=BigInteger)
    excluded_devices: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class LibraryListen(SQLModel, table=True):
    """Metadata snapshot. Track IDs can outlive an indexed folder without retaining paths."""

    id: str = Field(primary_key=True)
    profile_id: int = Field(default=1, index=True, foreign_key="listeningprofile.id")
    played_at: int = Field(sa_type=BigInteger, index=True)
    track_id: int
    album_id: int
    title: str
    artist: str
    album: str
    album_artist: str
    duration: float
    disc: int | None = None
    track: int | None = None
    source_format: str | None = None
    seconds: float | None = None
    coverage: float | None = None


class LastfmPlay(SQLModel, table=True):
    """A play for Last.fm. Finished rows stay for a while so that a repeated report is not sent twice."""

    id: str = Field(primary_key=True)
    played_at: int = Field(sa_type=BigInteger, index=True)
    title: str
    artist: str
    album: str
    album_artist: str
    duration: float
    track: int | None = None
    status: str = "pending"  # pending | done


class LibrarySharedPlaylist(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("scope", "name_key", name="uq_scope_name"), {"sqlite_autoincrement": True})

    id: int | None = Field(default=None, primary_key=True)
    name: str
    scope: int = 0
    name_key: str
    track_ids: list[int] = Field(sa_column=Column(JSON, nullable=False))
    comment: str = ""
    created_at: int = Field(sa_type=BigInteger)
    updated_at: int = Field(sa_type=BigInteger)
    revision: int = 1


class LibrarySharedFavorite(SQLModel, table=True):
    track_id: int = Field(primary_key=True)
    scope: int = Field(default=0, primary_key=True)
    created_at: int = Field(sa_type=BigInteger)


class SourceAlbumCache(SQLModel, table=True):
    """Lightweight cached header metadata for album folders in FLACFLOW_SOURCE."""

    folder_rel: str = Field(primary_key=True)
    sig_mtime_ns: int = Field(sa_type=BigInteger)
    sig_size: int = Field(sa_type=BigInteger)
    sig_count: int = 0
    sample_rel: str = ""
    meta: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))


class Suspended(SQLModel, table=True):
    id: int = Field(primary_key=True)
    info: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    payload: bytes


class Activity(SQLModel, table=True):
    __table_args__ = {"sqlite_autoincrement": True}
    id: int | None = Field(default=None, primary_key=True)
    batch: str = Field(index=True)
    created: str
    kind: str
    src: str
    dest: str
    before: str = ""
    after: str = ""
    signature: str = ""
    expires: str | None = None
    backup: str = ""
    status: str = "pending"


class ListeningProfile(SQLModel, table=True):
    """IDs survive renames and aren't reused by other listeners."""

    __table_args__ = (
        Index("one_default_listener", "is_default", unique=True, sqlite_where=text("is_default = 1")),
        {"sqlite_autoincrement": True},
    )

    id: int | None = Field(default=None, primary_key=True)
    name: str
    name_key: str = Field(unique=True)
    is_default: bool = False
    created_at: int = Field(sa_type=BigInteger)
    updated_at: int = Field(sa_type=BigInteger)


class EditionCopy(SQLModel, table=True):
    """Confirmed local identity, retained when a folder leaves the index."""

    id: str = Field(primary_key=True)
    family: str = Field(index=True)
    edition: str
    album_id: int | None = Field(default=None, unique=True, foreign_key="libraryalbum.id", ondelete="SET NULL")
    digest: str
    label: str


class EditionRejection(SQLModel, table=True):
    left_id: str = Field(primary_key=True)
    right_id: str = Field(primary_key=True)


class EditionFavorite(SQLModel, table=True):
    profile_id: int = Field(primary_key=True, foreign_key="listeningprofile.id", ondelete="CASCADE")
    family: str = Field(primary_key=True)
    copy_id: str


class LibraryEvidence(SQLModel, table=True):
    album_id: int = Field(primary_key=True, foreign_key="libraryalbum.id", ondelete="CASCADE")
    value: str = Field(primary_key=True, index=True)

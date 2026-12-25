"""Optional Last.fm scrobbling of plays measured by the web player.

Plays wait in the database until Last.fm accepts them. Requests carry track details and the start time,
never paths. The API key, shared secret and session key stay in the local database (or the environment)
and are never returned by the API or included in the settings file.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from sqlalchemy import Engine, delete
from sqlmodel import Session, col, select

from ..db.models import LastfmPlay, LibraryAlbum, LibraryListen, LibraryTrack
from ..db.session import begin_write
from ..i18n import LocalizedError, Msg
from . import cover_search, general, http_policy
from .export import profiles as prof

log = logging.getLogger("flacflow.lastfm")

API_URL = "https://ws.audioscrobbler.com/2.0/"
AUTH_URL = "https://www.last.fm/api/auth/"
SETTING_ACCOUNT = "lastfm_account"  # {"user", "session_key", "app", "enabled", "since", "error"}
MERGED_SEARCH = "every_search"  # legacy True only authorized filling short lists
SETTING_SUGGESTIONS = "lastfm_suggestions"  # separate consent from scrobbling
TIMEOUT = 15.0
MAX_BYTES = 1024 * 1024
BATCH = 50
MIN_DURATION = 30.0
MAX_WAIT_S = 240.0
KEEP_MS = 14 * 86_400_000  # older plays are dropped: Last.fm refuses timestamps too far in the past
TOKEN_TTL = 3600.0
RETRY_FIRST, RETRY_MAX = 60.0, 3600.0

RECONNECT = {4, 9, 14, 15}
CREDENTIALS = {10, 13, 26}
TRANSIENT = {8, 11, 16, 29}


class LastfmError(LocalizedError):
    def __init__(self, message: Msg, code: int = 0, *, transient: bool = False) -> None:
        super().__init__(message)
        self.code, self.transient = code, transient


def signature(params: dict[str, str], secret: str) -> str:
    text = "".join(k + params[k] for k in sorted(params)) + secret
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()  # required by the Last.fm protocol


def _post(data: bytes, headers: dict[str, str]) -> bytes:
    """One POST (tests replace it). An API error arrives as JSON with an HTTP error status."""
    req = urllib.request.Request(API_URL, data=data, headers=headers, method="POST")  # noqa: S310
    try:
        with http_policy.OPENER.open(req, timeout=TIMEOUT) as resp:
            return resp.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        with exc:
            body = exc.read(MAX_BYTES)
        if exc.code == 429 or exc.code >= 500 or not body.lstrip().startswith(b"{"):
            raise LastfmError(Msg("lastfm.unavailable"), transient=True) from exc
        return body


def call(method: str, params: dict[str, str], key: str, secret: str, version: str) -> dict[str, Any]:
    signed = {**params, "method": method, "api_key": key}
    form = {**signed, "api_sig": signature(signed, secret), "format": "json"}
    headers = {"User-Agent": cover_search.user_agent(version), "Content-Type": "application/x-www-form-urlencoded"}
    try:
        answer = json.loads(_post(urllib.parse.urlencode(form).encode(), headers))
    except (OSError, ValueError) as exc:
        raise LastfmError(Msg("lastfm.unavailable"), transient=True) from exc
    if not isinstance(answer, dict):
        raise LastfmError(Msg("lastfm.unavailable"), transient=True)
    if "error" in answer:
        try:
            code = int(answer["error"])
        except (TypeError, ValueError):
            code = 0
        if code in TRANSIENT:
            raise LastfmError(Msg("lastfm.unavailable"), code, transient=True)
        name = ("credentials" if code in CREDENTIALS else "unauthorized" if code == 14
                else "reconnect" if code in RECONNECT else "refused")
        raise LastfmError(Msg(f"lastfm.{name}", code=code) if name == "refused" else Msg(f"lastfm.{name}"), code)
    return answer


# ------------------------------------------------------------------ account


def _app(key: str, secret: str) -> str:
    """Which application a session belongs to, without storing its credentials twice."""
    return hashlib.sha256(f"{key}:{secret}".encode()).hexdigest()


def account(session: Session) -> dict[str, Any]:
    value = prof.get_setting(session, SETTING_ACCOUNT)
    return dict(value) if isinstance(value, dict) else {}


def view(session: Session) -> dict[str, Any]:
    (key, key_origin), (secret, secret_origin) = general.lastfm_credentials(session)
    state = account(session)
    linked = bool(state.get("session_key"))
    error = state.get("error")
    if linked and state.get("app") != _app(key, secret):
        error = "reconnect"
    return {
        "api_key": key_origin, "secret": secret_origin, "user": state.get("user") if linked else None,
        "suggestions": prof.get_setting(session, SETTING_SUGGESTIONS) == MERGED_SEARCH,
        "suggestions_review": prof.get_setting(session, SETTING_SUGGESTIONS) is True,
        "enabled": linked and state.get("enabled") is True, "error": error if linked else None,
        "pending": len(session.exec(select(LastfmPlay.id).where(LastfmPlay.status == "pending")).all()),
    }


def save_credentials(session: Session, key: str | None, secret: str | None) -> None:
    """``None`` keeps a value, ``""`` clears it. Values set in the environment are left alone."""
    begin_write(session)
    current = general.lastfm_credentials(session)
    for value, (_old, origin), setting in zip(
        (key, secret), current, (general.SETTING_LASTFM_KEY, general.SETTING_LASTFM_SECRET), strict=True,
    ):
        if value is not None and origin != "env":
            prof.store_setting(session, setting, general.validate_lastfm(value))
    session.commit()


def link(session: Session, user: str, session_key: str, app: str) -> None:
    begin_write(session)
    old = account(session)
    same = old.get("user") == user
    if not same:  # waiting plays belong to the previous profile
        session.exec(delete(LastfmPlay))
    prof.store_setting(session, SETTING_ACCOUNT, {
        "user": user, "session_key": session_key, "app": app, "error": None,
        "enabled": same and old.get("enabled") is True, "since": old.get("since", 0) if same else 0,
    })
    session.commit()


def unlink(session: Session) -> None:
    begin_write(session)
    prof.store_setting(session, SETTING_ACCOUNT, None)
    session.exec(delete(LastfmPlay))
    session.commit()


def enable(session: Session, enabled: bool, now: int) -> None:
    begin_write(session)
    state = account(session)
    if not state.get("session_key"):
        raise LastfmError(Msg("lastfm.not_connected"))
    if state.get("enabled") is not enabled:
        state.update(enabled=enabled, since=now)
        if not enabled:
            forget(session)
        prof.store_setting(session, SETTING_ACCOUNT, state)
    session.commit()


# ------------------------------------------------------------------ queue


def active(session: Session) -> bool:
    state = account(session)
    return bool(state.get("session_key")) and state.get("enabled") is True


def _ready(session: Session) -> tuple[str, str, str] | None:
    """``(key, secret, session key)`` when plays can be sent now."""
    (key, _), (secret, _) = general.lastfm_credentials(session)
    state = account(session)
    if not active(session) or state.get("error") or state.get("app") != _app(key, secret):
        return None
    return key, secret, state["session_key"]


def forget(session: Session, event_id: str | None = None) -> None:
    """Drop plays not sent yet (the caller commits)."""
    rows = delete(LastfmPlay).where(col(LastfmPlay.status) == "pending")
    session.exec(rows if event_id is None else rows.where(col(LastfmPlay.id) == event_id))


def accepts(session: Session, started_at: int, now: int) -> bool:
    """Only plays that started after the listener turned scrobbling on."""
    return active(session) and started_at >= max(account(session).get("since") or 0, now - KEEP_MS)


def play_of(event: LibraryListen, track: LibraryTrack, album: LibraryAlbum) -> LastfmPlay:
    """The play as Last.fm should see it. Last.fm takes one name per field, so separate artist values send the
    first, like other players. The Library joins them for display, which would create an artist that does not exist."""
    tags = {**track.album_tags, **(track.browse_tags or {})}

    def first(key: str) -> str:
        return next((value for value in tags.get(key, []) if value.strip()), "")

    artist = first("ARTIST") or event.artist
    # Without the tag, use the track artist only if the whole album shares it.
    album_artist = first("ALBUMARTIST") or (artist if album.artist else "")
    return LastfmPlay(
        id=event.id, played_at=event.played_at, title=event.title, artist=artist, album=event.album,
        album_artist=album_artist, duration=event.duration, track=event.track,
    )


def queue(session: Session, play: LastfmPlay, seconds: float) -> bool:
    """Queue one play when it reaches the Last.fm threshold (the caller commits). Reports repeat: the id is unique."""
    if play.duration <= MIN_DURATION or seconds < min(play.duration / 2, MAX_WAIT_S):
        return False
    if not play.artist.strip() or not play.title.strip() or session.get(LastfmPlay, play.id) is not None:
        return False
    session.add(play)
    return True


def details(play: LastfmPlay) -> dict[str, str]:
    values = {
        "artist": play.artist, "track": play.title, "album": play.album, "albumArtist": play.album_artist,
        "duration": str(round(play.duration)), "trackNumber": str(play.track) if play.track else "",
    }
    return {name: value for name, value in values.items() if value.strip()}


def _form(plays: list[LastfmPlay]) -> dict[str, str]:
    return {
        f"{name}[{i}]": value for i, play in enumerate(plays)
        for name, value in {**details(play), "timestamp": str(play.played_at // 1000)}.items()
    }


class LastfmScrobbler:
    """Connects the account and sends waiting plays from one daemon thread."""

    def __init__(self, engine: Engine, version: str) -> None:
        self.engine, self.version = engine, version
        self._wake, self._stop = threading.Event(), threading.Event()
        self._lock = threading.Lock()
        self._token: tuple[str, str, float] | None = None
        self._thread: threading.Thread | None = None
        self._now: dict[str, str] | None = None
        self._now_thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="lastfm", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def poke(self) -> None:
        self._wake.set()

    def now_playing(self, track: dict[str, str]) -> None:
        """Announce the current track without blocking. Only the latest one matters and it is never retried."""
        if "artist" not in track or "track" not in track:
            return
        with self._lock:
            self._now = track
            if self._now_thread is None:
                self._now_thread = threading.Thread(target=self._announce, name="lastfm-now", daemon=True)
                self._now_thread.start()

    def _announce(self) -> None:
        while True:
            with self._lock:
                track, self._now = self._now, None
                if track is None or self._stop.is_set():
                    self._now_thread = None
                    return
            try:
                with Session(self.engine) as session:
                    ready = _ready(session)
                if ready is not None:
                    key, secret, session_key = ready
                    call("track.updateNowPlaying", {**track, "sk": session_key}, key, secret, self.version)
            except LastfmError as exc:  # the scrobble reports a lasting problem
                log.info("Now playing not sent to Last.fm (error %s)", exc.code)
            except Exception:  # noqa: BLE001 - scrobbling never breaks playback
                log.exception("Now playing not sent to Last.fm")

    def _credentials(self) -> tuple[str, str]:
        with Session(self.engine) as session:
            (key, _), (secret, _) = general.lastfm_credentials(session)
        if not key or not secret:
            raise LastfmError(Msg("lastfm.credentials_missing"))
        return key, secret

    def begin(self) -> str:
        """The Last.fm page where the listener authorizes this application."""
        key, secret = self._credentials()
        token = call("auth.getToken", {}, key, secret, self.version).get("token")
        if not isinstance(token, str) or not token:
            raise LastfmError(Msg("lastfm.unavailable"), transient=True)
        with self._lock:
            self._token = (token, _app(key, secret), time.monotonic() + TOKEN_TTL)
        return AUTH_URL + "?" + urllib.parse.urlencode({"api_key": key, "token": token})

    def complete(self) -> None:
        key, secret = self._credentials()
        with self._lock:
            waiting = self._token
        if waiting is None or waiting[1] != _app(key, secret) or waiting[2] < time.monotonic():
            raise LastfmError(Msg("lastfm.restart"))
        answer = call("auth.getSession", {"token": waiting[0]}, key, secret, self.version).get("session")
        if not isinstance(answer, dict) or not answer.get("key") or not answer.get("name"):
            raise LastfmError(Msg("lastfm.unavailable"), transient=True)
        with self._lock:
            self._token = None
        with Session(self.engine) as session:
            link(session, str(answer["name"]), str(answer["key"]), waiting[1])
        self.poke()

    def _loop(self) -> None:
        delay = 0.0
        while not self._stop.is_set():
            # New plays must not cut a backoff short.
            if delay:
                self._stop.wait(delay)
            if self._stop.is_set():
                return
            self._wake.clear()
            try:
                done = self.flush()
            except Exception:  # noqa: BLE001 - scrobbling never breaks playback
                log.exception("Last.fm queue not processed")
                done = False
            if done:
                delay = 0.0
                self._wake.wait(RETRY_MAX)
            else:
                delay = min(RETRY_MAX, delay * 2 or RETRY_FIRST)

    def flush(self) -> bool:
        """Send every waiting play. ``False`` asks for a later retry."""
        while not self._stop.is_set():
            with Session(self.engine) as session:
                begin_write(session)
                cutoff = time.time_ns() // 1_000_000 - KEEP_MS
                session.exec(delete(LastfmPlay).where(col(LastfmPlay.played_at) < cutoff))
                session.commit()
                ready = _ready(session)
                if ready is None:
                    return True
                key, secret, session_key = ready
                plays = list(session.exec(
                    select(LastfmPlay).where(LastfmPlay.status == "pending")
                    .order_by(col(LastfmPlay.played_at), col(LastfmPlay.id)).limit(BATCH)
                ).all())
                session.expunge_all()
            if not plays:
                return True
            try:
                self._send(plays, session_key, key, secret)
            except LastfmError as exc:
                if exc.transient:
                    return False
                self._block(session_key, "credentials" if exc.code in CREDENTIALS else "reconnect")
                return True
        return True

    def _send(self, plays: list[LastfmPlay], session_key: str, key: str, secret: str) -> None:
        try:
            call("track.scrobble", {**_form(plays), "sk": session_key}, key, secret, self.version)
        except LastfmError as exc:
            if exc.transient or exc.code in RECONNECT | CREDENTIALS:
                raise
            if len(plays) > 1:  # one malformed play must not discard the others
                for play in plays:
                    self._send([play], session_key, key, secret)
                return
            log.warning("Last.fm refused a play (error %s)", exc.code)
        # Plays that Last.fm filters out are also final: sending them again gives the same answer.
        with Session(self.engine) as session:
            begin_write(session)
            for row in session.exec(select(LastfmPlay).where(col(LastfmPlay.id).in_([p.id for p in plays]))):
                row.status = "done"
                session.add(row)
            session.commit()

    def _block(self, session_key: str, error: str) -> None:
        with Session(self.engine) as session:
            begin_write(session)
            state = account(session)
            if state.get("session_key") == session_key:
                state["error"] = error
                prof.store_setting(session, SETTING_ACCOUNT, state)
            session.commit()

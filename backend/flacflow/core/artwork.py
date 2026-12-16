"""Private, temporary originals. A ticket identifies provenance, a digest identifies bytes."""

from __future__ import annotations

import hashlib
import io
import secrets
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from ..i18n import Msg, fail
from . import cover_search as cs
from . import covers

TTL = 30 * 60
MAX_CACHE = 384 * 1024 * 1024
MAX_TICKETS = 4096
MAX_PIXELS = 32_000_000
TRANSFER_LIMIT = 3
Key = tuple[int, str, str]


@dataclass
class Ticket:
    key: Key
    album: int
    expires: float
    pinned: str = ""


@dataclass
class Asset:
    digest: str
    info: covers.ImageInfo
    path: Path
    preview: Path
    size: int
    expires: float

    def view(self) -> dict[str, str | int]:
        return {"sha256": self.digest, "width": self.info.width, "height": self.info.height,
                "format": self.info.ext, "bytes": self.size}


@dataclass
class Transfer:
    future: Future[Asset]
    stop: threading.Event
    users: int = 0


def _save(key: Key, dest: Path, version: str, stop: threading.Event) -> None:
    _, provider, url = key
    deadline = time.monotonic() + 40

    def receive(address: str) -> tuple[int, str | None]:
        req = urllib.request.Request(address, headers={"User-Agent": cs.user_agent(version), "Accept": "image/*"})
        try:
            with urllib.request.build_opener(cs._NoRedirect).open(req, timeout=cs.TIMEOUT) as response:
                if response.status != 200:
                    raise cs.CoverSearchError(Msg("cover_search.download_failed"))
                length = response.headers.get("Content-Length")
                expected = int(length) if length is not None else None
                if expected is not None and expected > covers.MAX_IMAGE_BYTES:
                    raise covers.CoverError(Msg("cover.too_large"))
                with dest.open("wb") as file:
                    while True:
                        if stop.is_set() or time.monotonic() > deadline:
                            raise TimeoutError
                        block = response.read1(65536)
                        if not block:
                            break
                        if file.tell() + len(block) > covers.MAX_IMAGE_BYTES:
                            raise covers.CoverError(Msg("cover.too_large"))
                        file.write(block)
                    if expected is not None and expected != file.tell():
                        raise cs.CoverSearchError(Msg("cover_search.download_failed"))
                return 200, None
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code in (301, 302, 303, 307, 308):
                return exc.code, exc.headers.get("Location")
            raise

    cs._follow(url, lambda u: cs.host_allowed(provider, u), receive)


class Artwork:
    def __init__(self, root: Path, version: str) -> None:
        self.root, self.version = root, version
        shutil.rmtree(root, ignore_errors=True)
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=TRANSFER_LIMIT, thread_name_prefix="artwork")
        self.decoder = threading.Lock()
        self.tickets: dict[str, Ticket] = {}
        self.cache: dict[Key, Asset] = {}
        self.active: dict[Key, Transfer] = {}
        self.closed = threading.Event()
        self.cleaner = threading.Thread(target=self._sweep, daemon=True)
        self.cleaner.start()

    def _sweep(self) -> None:
        while not self.closed.wait(60):
            with self.lock:
                self._prune()

    def clear(self) -> None:
        with self.lock:
            for task in self.active.values():
                task.stop.set()
            self.active.clear()
            self.cache.clear()
            self.tickets.clear()
            shutil.rmtree(self.root, ignore_errors=True)

    def shutdown(self) -> None:
        self.closed.set()
        self.clear()
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.cleaner.join()

    def _prune(self, needed: int = 0) -> None:
        now = time.monotonic()
        self.tickets = {i: t for i, t in self.tickets.items() if t.expires > now}
        pinned = {(t.key[0], t.pinned) for t in self.tickets.values() if t.pinned}
        unique = {a.path: a for a in self.cache.values()}
        sizes = {a.path: a.size + a.preview.stat().st_size for a in unique.values() if a.preview.exists()}
        total = sum(sizes.values()) + needed
        for a in sorted(unique.values(), key=lambda a: a.expires):
            missing = not a.path.exists() or not a.preview.exists()
            if not missing and ((int(a.path.parent.name), a.digest) in pinned or (total <= MAX_CACHE and a.expires > now)):
                continue
            self.cache = {k: v for k, v in self.cache.items() if v.path != a.path}
            total -= sizes.get(a.path, 0)
            a.path.unlink(missing_ok=True)
            a.preview.unlink(missing_ok=True)
        if total > MAX_CACHE:
            raise covers.CoverError(Msg("cover_search.cache_full"))

    def issue(self, workspace: int, album: int, provider: str, url: str) -> str:
        with self.lock:
            if len(self.tickets) >= MAX_TICKETS:
                self._prune()
                if len(self.tickets) >= MAX_TICKETS:
                    oldest = next((k for k, t in self.tickets.items() if not t.pinned), None)
                    if not oldest:
                        raise fail(503, "cover_search.cache_full")
                    del self.tickets[oldest]
            token = secrets.token_hex(18)
            self.tickets[token] = Ticket((workspace, provider, url), album, time.monotonic() + TTL)
            return token

    def ticket(self, workspace: int, album: int, token: str) -> Ticket:
        with self.lock:
            t = self.tickets.get(token)
            if not t or t.key[0] != workspace or t.album != album or t.expires <= time.monotonic():
                raise fail(409, "cover_search.expired")
            return t

    def start(self, ticket: Ticket) -> Transfer:
        with self.lock:
            self._prune()
            key = ticket.key
            task = self.active.get(key)
            if not task or task.stop.is_set() or task.future.done():
                stop = threading.Event()
                task = Transfer(self.pool.submit(self._prepare, key, stop), stop)
                self.active[key] = task
            task.users += 1
            return task

    def leave(self, ticket: Ticket, task: Transfer) -> None:
        with self.lock:
            task.users -= 1
            if not task.users:
                task.stop.set()
                if self.active.get(ticket.key) is task:
                    del self.active[ticket.key]

    def _prepare(self, key: Key, stop: threading.Event) -> Asset:
        with self.lock:
            if stop.is_set():
                raise TimeoutError
            if asset := self.cache.get(key):
                asset.expires = time.monotonic() + TTL
                return asset
            folder = self.root / str(key[0])
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = tempfile.TemporaryDirectory(dir=folder)
        with tmp as name:
            path, preview = Path(name) / "original", Path(name) / "preview"
            _save(key, path, self.version, stop)
            with self.decoder:
                if stop.is_set():
                    raise TimeoutError
                data = path.read_bytes()
                info = covers.inspect_image(data, max_pixels=MAX_PIXELS)
                digest = hashlib.sha256(data).hexdigest()
                with Image.open(io.BytesIO(data)) as im:
                    im.thumbnail((512, 512))
                    ImageOps.exif_transpose(im).convert("RGB").save(preview, format="JPEG", quality=90)
            with self.lock:
                if stop.is_set():
                    raise TimeoutError
                target = folder / digest
                asset = next((a for a in self.cache.values() if a.path == target), None)
                if not asset:
                    self._prune(len(data) + preview.stat().st_size)
                    asset = Asset(digest, info, target, target.with_suffix(".jpg"), len(data), 0)
                    preview.replace(asset.preview)
                    try:
                        path.replace(target)
                    except OSError:
                        asset.preview.unlink(missing_ok=True)
                        raise
                asset.expires = time.monotonic() + TTL
                self.cache[key] = asset
                return asset

    def read(self, ticket: Ticket, digest: str, *, preview: bool = False) -> tuple[bytes, str]:
        with self.lock:
            asset = self.cache.get(ticket.key)
            if not asset or digest != asset.digest or ticket.expires <= time.monotonic():
                raise fail(409, "cover_search.expired")
            try:
                data = (asset.preview if preview else asset.path).read_bytes()
            except OSError:
                raise fail(409, "cover_search.expired") from None
            if not preview and hashlib.sha256(data).hexdigest() != asset.digest:
                asset.path.unlink(missing_ok=True)
                raise fail(409, "cover_search.expired")
            asset.expires = time.monotonic() + TTL
            return data, "image/jpeg" if preview else asset.info.mime

    def pin(self, ticket: Ticket, digest: str) -> None:
        with self.lock:
            if digest:
                self.read(ticket, digest, preview=True)
            ticket.pinned = digest
            ticket.expires = time.monotonic() + TTL

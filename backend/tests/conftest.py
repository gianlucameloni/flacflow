from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC, Picture
from PIL import Image

from flacflow.main import create_app
from flacflow.settings import Settings


@pytest.fixture(scope="session")
def base_flac(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("tpl") / "base.flac"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.3:sample_rate=44100",
            "-ac",
            "2",
            "-c:a",
            "flac",
            str(out),
        ],
        check=True,
    )
    return out


def jpeg_bytes(color=(200, 30, 30), size=(64, 64)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def write_flac(
    base: Path, path: Path, tags: list[tuple[str, str]] | None = None, cover: bytes | None = None
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(base, path)
    f = FLAC(path)
    if f.tags is None:
        f.add_tags()
    del f.tags[:]
    for k, v in tags or []:
        f.tags.append((k, v))
    if cover:
        p = Picture()
        p.type, p.mime, p.data, p.width, p.height, p.depth = 3, "image/jpeg", cover, 64, 64, 24
        f.add_picture(p)
    f.save()
    return path


@pytest.fixture
def make_flac(base_flac: Path):
    def _make(
        path: Path, tags: list[tuple[str, str]] | None = None, cover: bytes | None = None
    ) -> Path:
        return write_flac(base_flac, path, tags, cover)

    return _make


@pytest.fixture(scope="session")
def migrated_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An empty database at the head revision, migrated once per session (per xdist worker) and copied
    into each test's config dir: the migrations cost about 40 ms, a file copy a fraction of that.
    (``legacy_roots`` only matters for rows that exist while migrating; a fresh database has none.)"""
    from flacflow.db.session import make_engine, run_migrations

    path = tmp_path_factory.mktemp("dbtpl") / "flacflow.db"
    engine = make_engine(path)
    run_migrations(engine)
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.exec_driver_sql("PRAGMA journal_mode=DELETE")  # one self-contained file
    engine.dispose()
    return path


@pytest.fixture
def settings(tmp_path: Path, migrated_db: Path) -> Settings:
    src = tmp_path / "source"
    src.mkdir()
    st = Settings(
        source=src,
        export_flac=tmp_path / "export" / "flac",
        export_mp3=tmp_path / "export" / "mp3",
        config=tmp_path / "config",
    )
    st.config.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(migrated_db, st.db_path)  # already migrated: the app start only checks the revision
    return st


def _build_library(root: Path, base: Path) -> Path:
    """A source tree: OTOTOY multi-disc folder, CD1/CD2 album, nested artist/album, cover file."""

    def make_flac(path: Path, tags: list[tuple[str, str]] | None = None, cover: bytes | None = None) -> Path:
        return write_flac(base, path, tags, cover)

    s = root / "Acquisti"
    cover = jpeg_bytes()
    for disc in (1, 2):
        for n in (1, 2):
            make_flac(
                s / "OTOTOY" / "Night" / f"{disc}_{n:02d}_T{disc}{n}.flac",
                [
                    ("Artist", "Yuki"),
                    ("ALBUM", "Night"),
                    ("TITLE", f"T{disc}{n}"),
                    ("DISCNUMBER", str(disc)),
                    ("TRACKNUMBER", f"{n}/2"),
                ],
                cover=cover,
            )
    for disc in (1, 2):
        for n in (1, 2, 3):
            make_flac(
                s / "Qobuz" / "Live" / f"CD{disc}" / f"{n:02d} x.flac",
                [
                    ("ARTIST", "Quartet"),
                    ("ALBUM", "Live"),
                    ("TITLE", f"x{disc}{n}"),
                    ("TRACKNUMBER", str(n)),
                ],
            )
    make_flac(
        s / "Nested" / "Rina" / "Blue" / "01 a.flac",
        [("artist", "Rina"), ("album", "Blue"), ("title", "E=mc2"), ("TRACKNUMBER", "1/1")],
    )
    make_flac(s / "Nested" / "Rina" / "Blue" / "._01 a.flac")  # AppleDouble junk, must be ignored
    (s / "Nested" / "Rina" / "Blue" / "cover.jpg").write_bytes(jpeg_bytes((0, 200, 0)))
    (s / "Nested" / "Rina" / "Blue" / "notes.pdf").write_bytes(b"%PDF")
    return s


@pytest.fixture(scope="session")
def library_template(tmp_path_factory: pytest.TempPathFactory, base_flac: Path) -> Path:
    """The ``library`` tree, written once per session (mutagen tagging of 11 files) and copied per test."""
    return _build_library(tmp_path_factory.mktemp("libtpl"), base_flac)


@pytest.fixture
def library(settings: Settings, library_template: Path) -> Path:
    """The source tree of ``_build_library`` inside this test's source folder (fresh files: mtime is now)."""
    dest = settings.source / "Acquisti"
    shutil.copytree(library_template, dest, copy_function=shutil.copyfile)
    return dest


@pytest.fixture
def client(settings: Settings):
    app = create_app(settings)
    with TestClient(app) as c:
        yield c


def hash_tree(root: Path) -> dict[str, tuple[str, int]]:
    out: dict[str, tuple[str, int]] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = (
                hashlib.sha256(p.read_bytes()).hexdigest(),
                p.stat().st_mtime_ns,
            )
        else:
            out[str(p.relative_to(root)) + "/"] = ("dir", 0)
    return out


def wait_loaded(client: TestClient, timeout: float = 20) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        ws = client.get("/api/workspace").json()
        if ws["status"] in ("loaded", "error"):
            return ws
        time.sleep(0.05)
    raise TimeoutError("workspace did not load")


def wait_until(pred, timeout: float = 30, interval: float = 0.05, what: str = "the condition"):
    """Poll ``pred`` until it returns something truthy, and return that value.

    Always raises ``TimeoutError`` when the time is up (never lets a test go on as if the wait had succeeded),
    so a loaded runner shows up as a clear failure instead of a confusing assertion further down.
    """
    end = time.monotonic() + timeout
    while True:
        value = pred()
        if value:
            return value
        if time.monotonic() >= end:
            raise TimeoutError(f"timed out after {timeout}s waiting for {what}")
        time.sleep(interval)


# every state-changing API request must carry the X-FlacFlow header (CSRF guard): the tests'
# clients send it by default, like the frontend does
_orig_testclient_init = TestClient.__init__


def _testclient_init(self, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
    kw["headers"] = {"X-FlacFlow": "1", **(kw.get("headers") or {})}
    _orig_testclient_init(self, *a, **kw)


TestClient.__init__ = _testclient_init  # type: ignore[method-assign]


# API messages are {"code", "params", "message"} (DESIGN 15.3). Tests that check the wording read the
# Italian rendering (no X-FlacFlow-Lang header = the default language): ``Response.json()`` replaces every
# message by its text; ``Response.json(raw=True)`` returns the structure with the codes.
import httpx  # noqa: E402

_orig_json = httpx.Response.json


def _flatten(obj):  # noqa: ANN001, ANN202
    if isinstance(obj, dict):
        if set(obj) == {"code", "params", "message"}:
            return obj["message"]
        return {k: _flatten(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_flatten(v) for v in obj]
    return obj


def _response_json(self, *a, raw=False, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
    data = _orig_json(self, *a, **kw)
    return data if raw else _flatten(data)


httpx.Response.json = _response_json  # type: ignore[method-assign]


def txt(obj):  # noqa: ANN001, ANN201
    """Italian text of a message (or of a list / dict of messages) built by the core code."""
    from flacflow.i18n import is_msg, render

    if is_msg(obj):
        return render(obj, "it")
    if isinstance(obj, dict):
        return {k: txt(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [txt(v) for v in obj]
    return obj


class _JobDone:
    """What the synchronous cleanup endpoint used to answer: the report, once the background job is over."""

    def __init__(self, client, run_id, response):  # noqa: ANN001
        self._r = client.get(f"/api/export/runs/{run_id}/cleanup/status")
        self.status_code = 200 if self._r.json()["error"] is None else 500
        self.text = self._r.text

    def json(self, *a, raw=False, **kw):  # noqa: ANN001, ANN002, ANN003, ANN201
        st = self._r.json(raw=raw)
        return st["report"] if st["error"] is None else st["error"]


def cleanup_post(client, url, **kw):  # noqa: ANN001, ANN003, ANN201
    """POST a cleanup; a started job (202) is waited for and answered like the old synchronous endpoint."""
    r = client.post(url, **kw)
    if r.status_code != 202:
        return r  # refused before the job started
    client.app.state.cleanup.join(60)
    assert not client.app.state.cleanup.is_running()
    return _JobDone(client, url.split("/")[-2], r)

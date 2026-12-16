"""Read public Bandcamp credits on explicit request. No cookies, custom domains or redirects."""
import json
import re
import threading
import time
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.request import Request

from ..http_policy import OPENER

PUBLIC_RELEASE = re.compile(
    r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.bandcamp\.com/(?:album|track)/[a-z0-9_-]{1,250}/?"
)
MAX_BYTES = 2 * 1024 * 1024
_lock = threading.Lock()
_next = 0.0


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.fields: dict[str, str] = {}
        self.ld = False

    def add(self, key: str, value: object) -> None:
        if isinstance(value, str) and value.strip():
            self.fields.setdefault(key, value.strip())

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        self.ld = tag == "script" and values.get("type") == "application/ld+json"
        if raw := values.get("data-tralbum"):
            doc = json.loads(raw)
            current = doc.get("current") if isinstance(doc, dict) else None
            if isinstance(current, dict):
                for key in ("title", "about", "credits"):
                    self.add(key, current.get(key))

    def handle_endtag(self, tag):
        if tag == "script":
            self.ld = False

    def handle_data(self, data):
        if not self.ld:
            return
        try:
            doc = json.loads(data)
        except ValueError:
            return
        if isinstance(doc, dict) and doc.get("@type") in ("MusicAlbum", "MusicRecording"):
            self.add("title", doc.get("name"))
            self.add("description", doc.get("description"))


def preview(url: str) -> dict[str, str]:
    global _next
    if not PUBLIC_RELEASE.fullmatch(url):
        raise ValueError
    with _lock:
        if time.monotonic() < _next:
            raise TimeoutError
        _next = time.monotonic() + 2
    try:
        req = Request(url, headers={"User-Agent": "FlacFlow (+https://github.com/gianlucameloni/flacflow)"})
        with OPENER.open(req, timeout=8) as response:
            if response.headers.get_content_type() != "text/html":
                raise ValueError
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError
        page = _Page()
        page.feed(raw.decode("utf-8"))
        page.close()
        fields = page.fields
        parts = [fields.get("about") or fields.get("description"), fields.get("credits")]
        text = "\n\n".join(dict.fromkeys(x for x in parts if x))
        if not text or len(text) > 63999 or "\x00" in text:
            raise ValueError
        return {"source": url, "text": text, "title": fields.get("title", "")[:300]}
    except (HTTPException, OSError, RecursionError, AssertionError) as exc:
        raise ValueError from exc

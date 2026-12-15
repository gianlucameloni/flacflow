"""Shared policy for credentials and bounded, non-redirecting HTTP requests."""

import urllib.request
from typing import Any
from urllib.parse import urlsplit


def origin(url: Any) -> tuple[str, str, int | None]:
    """``(scheme, host, port)`` of a URL (default ports filled in), for the "same server?" check."""
    parts = urlsplit(str(url or "").strip())
    scheme = parts.scheme.lower()
    try:
        port = parts.port if parts.port is not None else {"http": 80, "https": 443}.get(scheme)
    except ValueError:
        port = None
    return scheme, (parts.hostname or "").lower(), port


def same_origin(a: Any, b: Any) -> bool:
    source = origin(a)
    return source[2] is not None and source == origin(b)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the tokens are in the request headers / query and must not be
    forwarded to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # noqa: ANN001, ANN201
        return None


OPENER = urllib.request.build_opener(_NoRedirect)

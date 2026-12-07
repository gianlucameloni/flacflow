"""Phase 20a: the frontend sends X-FlacFlow-Lang with every request (DESIGN 15.3); the CSRF guard accepts it."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("lang", ["it", "en"])
def test_lang_header_is_accepted_with_the_csrf_header(client, lang):
    h = {"X-FlacFlow": "1", "X-FlacFlow-Lang": lang}
    assert client.get("/api/workspace", headers=h).status_code == 200
    assert client.delete("/api/workspace", headers=h).status_code == 204


def test_lang_header_does_not_replace_the_csrf_header(client):
    # a state-changing call needs X-FlacFlow whatever language it asks for
    r = client.delete("/api/workspace", headers={"X-FlacFlow": "", "X-FlacFlow-Lang": "en"})
    assert r.status_code == 403
    assert "X-FlacFlow" in r.json()["detail"]

"""Phase 20a: the frontend sends X-FlacFlow-Lang with every request (DESIGN 15.3); the CSRF guard accepts it (that it never replaces the CSRF header is checked in test_regressions_races_and_limits)."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("lang", ["it", "en"])
def test_lang_header_is_accepted_with_the_csrf_header(client, lang):
    h = {"X-FlacFlow": "1", "X-FlacFlow-Lang": lang}
    assert client.get("/api/workspace", headers=h).status_code == 200
    assert client.delete("/api/workspace", headers=h).status_code == 204

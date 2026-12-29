from __future__ import annotations

from fastapi.testclient import TestClient

from flacflow.main import create_app


def test_browsers_check_for_a_new_build_before_reusing_the_page(settings, tmp_path):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<p>app</p>")
    (static / "icon.svg").write_text("<svg/>")
    settings.static_dir = static
    with TestClient(create_app(settings)) as client:
        for path in ("/", "/index.html"):
            response = client.get(path)
            assert response.text == "<p>app</p>" and response.headers["cache-control"] == "no-cache"
        assert client.get("/icon.svg").text == "<svg/>"
        assert client.get("/assets/old.js").status_code == 404
        redirect = client.get("/library?q=a", follow_redirects=False)
        assert redirect.headers["location"] == "./#/library?q=a"

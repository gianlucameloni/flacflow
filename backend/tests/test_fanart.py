"""Only synthetic credentials and local responses are used here."""

import json

import pytest

from flacflow.core import fanart

original_request = fanart._request
KEY = "x" * 32
GROUP = "00000000-0000-4000-8000-000000000001"
IMAGE = "https://assets.fanart.tv/fanart/music/artist/albumcover/front.jpg"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.delenv(fanart.ENV, raising=False)
    monkeypatch.setattr(fanart, "_request", lambda *_: pytest.fail("unexpected network call"))


def reply(group=GROUP):
    return 200, json.dumps(
        {
            "albums": [
                {"release_group_id": "other", "albumcover": [{"url": IMAGE + "other"}]},
                {
                    "release_group_id": group,
                    "albumcover": [
                        {"url": IMAGE},
                        {"url": IMAGE},
                        {"url": "https://example.org/example"},
                        {"url": IMAGE + "?query=bad"},
                        None,
                    ],
                },
            ]
        }
    ).encode()


def test_write_only_settings_and_precedence(client, monkeypatch):
    url = "/api/settings/general"
    check = url + "/test-fanart"
    assert client.get(url).json()["fanart_api_key"] == "none"
    assert client.post(check, json={}).json() == {"status": "absent"}
    assert client.put(url, json={"fanart_api_key": "bad"}).status_code == 400
    assert client.post(check, json={"key": "bad"}).json() == {"status": "invalid"}
    used = []

    def request(group, ua, key):
        used.append(key)
        return reply(group)

    monkeypatch.setattr(fanart, "_request", request)
    assert client.post(check, json={"key": KEY}).json() == {"status": "valid"}
    assert client.get(url).json()["fanart_api_key"] == "none"
    result = client.put(url, json={"fanart_api_key": KEY, "discogs_token": "demo"})
    assert result.json()["fanart_api_key"] == "setting" and KEY not in result.text
    for secrets in ("true", "false"):
        assert KEY not in client.get(f"/api/settings/file?include_secrets={secrets}").text
    assert KEY not in client.get(url).text
    monkeypatch.setenv(fanart.ENV, "y" * 32)
    assert client.put(url, json={"fanart_api_key": ""}).json()["fanart_api_key"] == "env"
    assert client.post(check, json={"key": KEY}).json() == {"status": "valid"}
    monkeypatch.delenv(fanart.ENV)
    assert client.post(check, json={}).json() == {"status": "valid"}
    assert used == [KEY, "y" * 32, KEY]
    cleared = client.put(url, json={"fanart_api_key": ""}).json()
    assert cleared["fanart_api_key"] == "none" and cleared["discogs_token"] == "setting"


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (401, "invalid"),
        (403, "invalid"),
        (404, "configured"),
        (429, "unavailable"),
        (503, "unavailable"),
        (200, "unavailable"),
    ],
)
def test_bad_responses(monkeypatch, code, status):
    monkeypatch.setattr(fanart, "_request", lambda *_: (code, KEY.encode()))
    assert fanart.lookup(GROUP, "test", KEY) == (status, [])


def test_matching_group_and_deduplication(monkeypatch):
    monkeypatch.setattr(fanart, "_request", lambda *_: reply())
    assert fanart.lookup(GROUP, "test", KEY) == ("valid", [IMAGE])


def test_personal_header_only(monkeypatch):
    monkeypatch.setattr(fanart, "_request", original_request)
    calls = []

    class Service:
        def __init__(self, host, timeout):
            assert host == "webservice.fanart.tv"

        def request(self, method, path, headers):
            calls.append((method, path, headers))

        def getresponse(self):
            return self

        status = 200

        def read(self, size):
            return reply()[1]

        def close(self):
            pass

    monkeypatch.setattr(fanart.http.client, "HTTPSConnection", Service)
    assert fanart.lookup(GROUP, "test", KEY) == ("valid", [IMAGE])
    assert calls == [
        ("GET", f"/v3.2/music/albums/{GROUP}", {"client-key": KEY, "User-Agent": "test"})
    ]

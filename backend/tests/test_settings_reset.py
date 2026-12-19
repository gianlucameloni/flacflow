import sqlite3

from flacflow.core import settings_reset
from flacflow.core.subsonic_devices import DeviceOptions

RESET = "/api/settings/reset"
GENERAL = "/api/settings/general"


def test_preview_backup_and_reset(client, settings):
    assert not client.get("/api/settings/busy").json()["busy"]
    original = client.get("/api/settings/file").json()
    devices = client.app.state.subsonic
    state = devices.read()
    secret = state.issue(DeviceOptions(name="Phone")).password.get_secret_value()
    devices.save(state)
    assert client.put(GENERAL, json={"cover_min_side": 712, "itunes_metadata": True}).is_success
    preview = client.post(RESET + "/preview")
    assert preview.json()["devices"] == ["Phone"] and secret not in preview.text
    assert client.get(GENERAL).json()["cover_min_side"] == 712
    payload = {"confirm": True, "token": preview.json()["token"]}
    assert client.post(RESET, json={**payload, "confirm": False}).status_code == 422
    result = client.post(RESET, json=payload)
    assert result.is_success, result.text
    folder = settings.config / "reset-backups" / result.json()["backup"]
    with sqlite3.connect(folder / "flacflow.db") as db:
        assert db.execute("SELECT value FROM appsetting WHERE key='cover_min_side'").fetchone()[0] in ("712", 712)
    assert secret in (folder / devices.path.name).read_text()
    assert not devices.read().devices
    assert client.get("/api/settings/file").json() == original
    assert not client.get(GENERAL).json()["itunes_metadata"]


def test_reset_rejects_stale_busy_or_failed_backup(client, monkeypatch):
    def payload():
        return {"confirm": True, "token": client.post(RESET + "/preview").json()["token"]}

    old = payload()
    assert client.put(GENERAL, json={"cover_min_side": 712}).is_success
    assert client.post(RESET, json=old).status_code == 409
    current = payload()
    with monkeypatch.context() as patch:
        patch.setattr(client.app.state.exporter, "is_running", lambda: True)
        assert client.get("/api/settings/busy").json()["busy"]
        assert client.post(RESET, json=current).status_code == 409

    def broken(*args):
        raise OSError("no space")

    monkeypatch.setattr(settings_reset, "snapshot", broken)
    assert client.post(RESET, json=current).status_code == 500
    assert client.get(GENERAL).json()["cover_min_side"] == 712


def test_reset_restores_profiles_and_rules_preserving_custom_paths(client, settings):
    from sqlmodel import Session

    from flacflow.db.models import ExportProfile

    custom = str(settings.export_flac / "custom")
    client.post("/api/providers", json={"name": "Custom", "use_common": False}).raise_for_status()
    doc = client.get("/api/settings/file").json()
    with Session(client.app.state.engine) as db:
        profile = db.get(ExportProfile, 1)
        db.add(ExportProfile(name="Duplicate", flac=profile.flac, mp3=profile.mp3,
                             opus=profile.opus, flac_lite=profile.flac_lite))
        db.add(ExportProfile(name="Other", flac={**profile.flac, "base_path": custom, "template": "{title}"},
                             mp3=profile.mp3, opus=profile.opus, flac_lite=profile.flac_lite))
        db.commit()
    preview = client.post(RESET + "/preview").json()
    assert "Custom" in preview["sections"]["providers"]["removed"]
    assert "Duplicate" in preview["sections"]["export_profiles"]["removed"]
    assert custom in preview["paths"]
    client.post(RESET, json={"confirm": True, "token": preview["token"]}).raise_for_status()
    data = client.get("/api/settings/file").json()
    assert "Custom" not in {provider["name"] for provider in data["providers"]}
    assert len(data["export_profiles"]) == 2
    flac = data["export_profiles"][1]["flac"]
    assert flac == {**doc["export_profiles"][0]["flac"], "base_path": custom}

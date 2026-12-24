import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from flacflow.core import listening_profiles as listeners
from flacflow.db.session import alembic_config, make_engine, run_migrations


def test_upgrade_preserves_existing_choices(tmp_path):
    engine = make_engine(tmp_path / "existing.db")
    command.upgrade(alembic_config(str(engine.url)), "0057")
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO librarylisteningoptions VALUES (1,1,0,9,NULL,0,'[]')")
    run_migrations(engine)
    run_migrations(engine)
    with Session(engine) as session:
        [first] = listeners.profiles(session)
        assert first.name == "Default" and first.is_default
        assert session.connection().exec_driver_sql(
            "SELECT enabled, retention_days, generation FROM librarylisteningoptions"
        ).one() == (1, 0, 9)


def test_lifecycle_and_rollback(tmp_path):
    engine = make_engine(tmp_path / "new.db")
    run_migrations(engine)
    with Session(engine) as session:
        [first] = listeners.profiles(session)
        original = first.id
        with pytest.raises(ValueError):
            listeners.remove(session, original)
        listeners.save(session, "  My   music ", original)
        with pytest.raises(listeners.DuplicateName):
            listeners.save(session, "ＭＹ music")
        for invalid in ("   ", "a" * 81):
            with pytest.raises(ValueError):
                listeners.save(session, invalid)
        second = listeners.save(session, "Anna").id
        session.commit()
        listeners.make_default(session, second)
        session.rollback()
        assert listeners.profiles(session)[0].id == original
        listeners.make_default(session, second)
        listeners.make_default(session, second)
        assert [(p.name, p.is_default) for p in listeners.profiles(session)] == [
            ("Anna", True), ("My music", False)
        ]
        listeners.remove(session, original)
        with pytest.raises(KeyError):
            listeners.require(session, original)
        assert listeners.save(session, "My music").id != original
        session.commit()
        with pytest.raises(IntegrityError):
            session.connection().exec_driver_sql("UPDATE listeningprofile SET is_default = 1")


def test_web_profile_lifecycle_and_delete_preview(client):
    url = "/api/library/listeners"
    assert client.get(url).json() == [{"name": "Default", "id": 1, "is_default": True}]
    assert client.post(url, json={"name": "default"}).status_code == 409
    assert client.post(url, json={"name": "  "}).status_code == 422
    new = client.post(url, json={"name": "Anna"}).json()["id"]
    item = f"{url}/{new}"
    assert client.put(item + "/default").is_success
    assert client.get(url).json()[0]["id"] == new
    old = client.get(item).json()
    assert client.request("DELETE", item, json=old).status_code == 409
    assert client.put(url + "/1/default").is_success
    assert client.put(item, json={"name": "Home"}).is_success
    assert client.request("DELETE", item, json=old).status_code == 409
    device = client.post("/api/subsonic/devices", json={"name": "Phone", "profile_id": new}).json()
    preview = client.get(item).json()
    assert preview["devices"] == ["Phone"]
    assert client.request("DELETE", item, json=preview).status_code == 409
    assert client.delete("/api/subsonic/devices/" + device["username"]).is_success
    assert client.request("DELETE", item, json=client.get(item).json()).is_success
    assert client.get(item).status_code == 404

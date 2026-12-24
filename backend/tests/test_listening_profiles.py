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

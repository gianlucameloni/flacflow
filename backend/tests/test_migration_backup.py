import os
import shutil
import sqlite3
from contextlib import closing

import pytest
from alembic import command

from flacflow.db.recovery import RecoveryError
from flacflow.db.session import alembic_config, make_engine, run_migrations


def previous_database(path):
    engine = make_engine(path)
    command.upgrade(alembic_config(str(engine.url)), "0053")
    return engine


def test_snapshot_includes_wal_and_can_be_restored(tmp_path):
    path = tmp_path / "Música 東京 % #.db"
    engine = previous_database(path)
    folder = tmp_path / "migration-backups"
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE probe (value TEXT)")
        writer.execute("INSERT INTO probe VALUES ('東京')")
        writer.commit()
        assert path.with_name(path.name + "-wal").stat().st_size
        run_migrations(engine)
        assert writer.execute("SELECT * FROM alembic_version").fetchone() != ("0053",)
    run_migrations(engine)
    [backup] = folder.iterdir()
    assert backup.name.startswith("before-0053-") and backup.suffix == ".db"
    if os.name != "nt":
        assert backup.stat().st_mode & 0o077 == 0
    restored = tmp_path / "restored.db"
    shutil.copyfile(backup, restored)
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("SELECT * FROM alembic_version").fetchone() == ("0053",)
        assert db.execute("SELECT * FROM probe").fetchall() == [("東京",)]
        assert "source_sha256" not in {row[1] for row in db.execute("PRAGMA table_info(exportitem)")}
    run_migrations(make_engine(restored))
    assert len(list(folder.glob("*.db"))) == 2


def test_snapshot_failure_stops_upgrade(tmp_path):
    path = tmp_path / "flacflow.db"
    engine = previous_database(path)
    (tmp_path / "migration-backups").write_text("occupied")
    with pytest.raises(RecoveryError, match="stopped before updating"):
        run_migrations(engine)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT * FROM alembic_version").fetchone() == ("0053",)
        assert "source_sha256" not in {row[1] for row in db.execute("PRAGMA table_info(exportitem)")}


def test_fresh_current_and_unknown_schemas_do_not_create_copies(tmp_path):
    path = tmp_path / "flacflow.db"
    engine = make_engine(path)
    run_migrations(engine)
    run_migrations(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE alembic_version SET version_num='9999'")
    with pytest.raises(RecoveryError, match="9999.*restore a compatible backup"):
        run_migrations(engine)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT * FROM alembic_version").fetchone() == ("9999",)
    assert not (tmp_path / "migration-backups").exists()

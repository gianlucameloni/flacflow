"""Engine/session management (SQLite in WAL mode) + Alembic migration at startup."""

from collections.abc import Iterator
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, event
from sqlalchemy.pool import NullPool
from sqlmodel import Session, create_engine

from .recovery import protect_upgrade

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite", database=str(db_path)),
        connect_args={"check_same_thread": False, "timeout": 15},
        # No bounded pool: a request may wait for overlay.MUTATION_LOCK while holding a connection,
        # and the lock holder may need one more (nested Session). With QueuePool(5+10) about 15
        # queued edits exhausted the pool and the holder timed out. SQLite connections are cheap.
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=15000")
        cur.close()

    return engine


def alembic_config(db_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    return cfg


def run_migrations(engine: Engine, legacy_roots: dict[str, str] | None = None) -> None:
    """``alembic upgrade head``.

    SQLite foreign-key enforcement is switched off for the duration (it cannot be changed inside
    a transaction, so it happens before the first statement): table rebuilds - the only way to
    alter some SQLite schema, e.g. adding AUTOINCREMENT - would otherwise trip over child rows.
    ``legacy_roots`` (``{"flac": ..., "mp3": ...}``) are the folders migration 0011 assigns to
    existing profiles and history rows; by default they come from the environment.
    The result is verified with ``PRAGMA foreign_key_check`` before the commit.
    """
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    if legacy_roots is not None:
        cfg.attributes["legacy_roots"] = legacy_roots
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.commit()  # ends SQLAlchemy's autobegun txn (pysqlite itself has no BEGIN open)
        try:
            with conn.begin():
                # pysqlite legacy mode otherwise commits DDL before the first DML.
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                fresh = not conn.exec_driver_sql(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT 1"
                ).first()
                protect_upgrade(conn, cfg)
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                if fresh:
                    # Historical migrations seed a legacy schema, even on an empty database.
                    from ..core.tag_schema import SETTING_TAG_SCHEMA, default_schema
                    from .models import AppSetting

                    table = AppSetting.__table__
                    conn.execute(table.update().where(table.c.key == SETTING_TAG_SCHEMA).values(value=default_schema()))
                bad = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if bad:
                    raise RuntimeError(f"foreign key violations after migration: {bad[:5]}")
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.commit()


def begin_write(session: Session) -> None:
    """Reserve the SQLite writer before reading state for a dependent update."""
    connection = session.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def session_scope(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session

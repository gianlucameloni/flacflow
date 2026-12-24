"""Keep scope zero for existing shared collections. Positive scopes identify listeners."""
import sqlalchemy as sa
from alembic import op

revision = "0060"
down_revision = "0059"


def upgrade() -> None:
    # Preserve the high-water mark even when the most recent playlist was deleted.
    conn = op.get_bind()
    previous = conn.exec_driver_sql("SELECT seq FROM sqlite_sequence WHERE name='librarysharedplaylist'").scalar()
    with op.batch_alter_table("librarysharedplaylist", naming_convention={"uq": "uq_%(column_0_name)s"},
                              table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("scope", sa.Integer(), nullable=False, server_default="0"))
        batch.drop_constraint("uq_name_key", type_="unique")
        batch.create_unique_constraint("uq_scope_name", ["scope", "name_key"])
    if previous:
        conn.exec_driver_sql("DELETE FROM sqlite_sequence WHERE name='librarysharedplaylist'")
        conn.exec_driver_sql("INSERT INTO sqlite_sequence(name, seq) VALUES ('librarysharedplaylist', ?)", (previous,))
    op.create_table(
        "scopedfavorite",
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("scope", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("track_id", "scope", name="pk_scope_favorite"),
    )
    op.execute("INSERT INTO scopedfavorite(track_id, created_at) SELECT track_id, created_at FROM librarysharedfavorite")
    op.drop_table("librarysharedfavorite")
    op.rename_table("scopedfavorite", "librarysharedfavorite")


def downgrade() -> None:
    for table in ("librarysharedplaylist", "librarysharedfavorite"):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} WHERE scope != 0 LIMIT 1")).first():
            raise RuntimeError("Restore a pre-upgrade backup to preserve personal collections.")
    with op.batch_alter_table("librarysharedplaylist", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("uq_scope_name", type_="unique")
        batch.drop_column("scope")
        batch.create_unique_constraint("uq_name_key", ["name_key"])
    with op.batch_alter_table("librarysharedfavorite") as batch:
        batch.drop_constraint("pk_scope_favorite", type_="primary")
        batch.drop_column("scope")
        batch.create_primary_key("pk_favorite", ["track_id"])

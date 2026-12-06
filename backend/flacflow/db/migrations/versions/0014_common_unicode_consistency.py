"""add normalize_unicode (first) and check_consistency (before check_required) to the Common pipeline

Data migration for installs seeded before Phase 12 (DESIGN 13.3). Fresh installs get both from the
seed instead (the Common pipeline is empty when this runs, so nothing is inserted). Idempotent:
a type already present in Common is never inserted again.

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

rule = sa.table(
    "rule",
    sa.column("id", sa.Integer),
    sa.column("provider_id", sa.Integer),
    sa.column("pipeline", sa.String),
    sa.column("position", sa.Integer),
    sa.column("type", sa.String),
    sa.column("params", sa.JSON),
    sa.column("enabled", sa.Boolean),
)


def _insert(conn, rtype: str, params: dict, where) -> None:  # noqa: ANN001
    common = conn.execute(
        sa.select(rule.c.id, rule.c.type)
        .where(rule.c.pipeline == "common")
        .order_by(rule.c.position, rule.c.id)
    ).all()
    if not common or any(t == rtype for _, t in common):
        return
    ids = [i for i, _ in common]
    idx = where([t for _, t in common])
    conn.execute(
        sa.insert(rule).values(
            provider_id=None, pipeline="common", position=idx, type=rtype, params=params, enabled=True
        )
    )
    new_id = conn.execute(
        sa.select(sa.func.max(rule.c.id)).where(rule.c.type == rtype, rule.c.pipeline == "common")
    ).scalar_one()
    order = [*ids[:idx], new_id, *ids[idx:]]
    for pos, rid in enumerate(order):
        conn.execute(sa.update(rule).where(rule.c.id == rid).values(position=pos))


def upgrade() -> None:
    conn = op.get_bind()
    _insert(
        conn,
        "normalize_unicode",
        {"tags": [], "fullwidth": False, "spaces": True, "keys": False},
        lambda types: 0,
    )
    _insert(
        conn,
        "check_consistency",
        {
            "tags": ["ALBUM", "ALBUMARTIST", "DATE", "DISCTOTAL", "GENRE", "LABEL", "COMPILATION"],
            "missing_is_difference": ["ALBUM", "ALBUMARTIST", "DATE"],
        },
        lambda types: types.index("check_required") if "check_required" in types else len(types),
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.delete(rule).where(
            rule.c.pipeline == "common", rule.c.type.in_(["normalize_unicode", "check_consistency"])
        )
    )

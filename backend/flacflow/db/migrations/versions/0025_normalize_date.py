"""add normalize_date to the Common pipeline (DESIGN 18.8)

Data migration for installs seeded before the rule existed. The rule goes right before the Common
``tag_whitelist`` (at the end when there is none), enabled, with its default parameters. Fresh installs get it
from the seed instead (the Common pipeline is empty when this runs, so nothing is inserted). Idempotent: a
Common pipeline that already has a ``normalize_date`` is left alone. The downgrade removes the
``normalize_date`` rules of the Common pipeline.

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

TYPE = "normalize_date"
PARAMS = {"tags": ["DATE", "ORIGINALDATE"], "placeholder_year_only": True}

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


def upgrade() -> None:
    conn = op.get_bind()
    common = conn.execute(
        sa.select(rule.c.id, rule.c.type).where(rule.c.pipeline == "common").order_by(rule.c.position, rule.c.id)
    ).all()
    if not common or any(t == TYPE for _, t in common):
        return
    ids = [i for i, _ in common]
    types = [t for _, t in common]
    idx = types.index("tag_whitelist") if "tag_whitelist" in types else len(types)
    conn.execute(
        sa.insert(rule).values(
            provider_id=None, pipeline="common", position=idx, type=TYPE, params=PARAMS, enabled=True
        )
    )
    new_id = conn.execute(
        sa.select(sa.func.max(rule.c.id)).where(rule.c.type == TYPE, rule.c.pipeline == "common")
    ).scalar_one()
    for pos, rid in enumerate([*ids[:idx], new_id, *ids[idx:]]):
        conn.execute(sa.update(rule).where(rule.c.id == rid).values(position=pos))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.delete(rule).where(rule.c.pipeline == "common", rule.c.type == TYPE))
    ids = [i for (i,) in conn.execute(
        sa.select(rule.c.id).where(rule.c.pipeline == "common").order_by(rule.c.position, rule.c.id)
    ).all()]
    for pos, rid in enumerate(ids):
        conn.execute(sa.update(rule).where(rule.c.id == rid).values(position=pos))

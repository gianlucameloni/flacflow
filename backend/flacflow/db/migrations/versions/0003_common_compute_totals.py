"""add compute_totals to the seeded Common pipeline (right before check_required)

Data migration for installs seeded before Phase 3. Fresh installs get it from the seed instead
(the Common pipeline is empty when this runs, so nothing is inserted).

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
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


def upgrade() -> None:
    conn = op.get_bind()
    common = conn.execute(
        sa.select(rule.c.id, rule.c.type)
        .where(rule.c.pipeline == "common")
        .order_by(rule.c.position, rule.c.id)
    ).all()
    if not common or any(t == "compute_totals" for _, t in common):
        return
    ids = [i for i, _ in common]
    idx = next((n for n, (_, t) in enumerate(common) if t == "check_required"), len(common))
    conn.execute(
        sa.insert(rule).values(
            provider_id=None, pipeline="common", position=idx, type="compute_totals",
            params={}, enabled=True,
        )
    )
    new_id = conn.execute(
        sa.select(sa.func.max(rule.c.id)).where(rule.c.type == "compute_totals", rule.c.pipeline == "common")
    ).scalar_one()
    order = [*ids[:idx], new_id, *ids[idx:]]
    for pos, rid in enumerate(order):
        conn.execute(sa.update(rule).where(rule.c.id == rid).values(position=pos))


def downgrade() -> None:
    op.get_bind().execute(
        sa.delete(rule).where(rule.c.pipeline == "common", rule.c.type == "compute_totals")
    )

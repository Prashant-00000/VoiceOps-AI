"""Add worker lease heartbeat columns to experiment_runs.

Revision ID: a8b3c1d4e5f6
Revises: 2f69251ab4e9
Create Date: 2026-12-22 09:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8b3c1d4e5f6"
down_revision: str | None = "2f69251ab4e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("experiment_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("worker_id", sa.String(length=80), nullable=True))
        batch_op.add_column(
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("experiment_runs", schema=None) as batch_op:
        batch_op.drop_column("heartbeat_at")
        batch_op.drop_column("worker_id")

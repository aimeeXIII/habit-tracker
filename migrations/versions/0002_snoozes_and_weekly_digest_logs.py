"""Отложенные напоминания (snoozes) и журнал недельных сводок.

Revision ID: 0002_snoozes_digests
Revises: 0001_initial
Create Date: 2026-12-20

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_snoozes_digests"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "weekly_digest_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("digest_on", sa.Date(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "digest_on", name="uq_weekly_digest_once"),
    )
    with op.batch_alter_table("weekly_digest_logs", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_weekly_digest_logs_user_id"), ["user_id"], unique=False
        )

    op.create_table(
        "snoozes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("habit_id", sa.Integer(), nullable=False),
        sa.Column("remind_at", sa.DateTime(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["habit_id"], ["habits.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("snoozes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_snoozes_habit_id"), ["habit_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_snoozes_remind_at"), ["remind_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("snoozes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_snoozes_remind_at"))
        batch_op.drop_index(batch_op.f("ix_snoozes_habit_id"))
    op.drop_table("snoozes")

    with op.batch_alter_table("weekly_digest_logs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_weekly_digest_logs_user_id"))
    op.drop_table("weekly_digest_logs")

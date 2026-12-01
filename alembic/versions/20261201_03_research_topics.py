"""add research topics, viewpoint_topics, and analyses.core_takeaway

Revision ID: 20261201_03
Revises: 20261130_02
Create Date: 2026-12-01 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261201_03"
down_revision: Union[str, None] = "20261130_02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "research_topics",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("normalized_name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("synthesis_summary", sa.JSON(), nullable=True),
        sa.Column("synthesis_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("synthesis_generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "normalized_name", name="uq_research_topic_user_name"),
    )
    op.create_index(op.f("ix_research_topics_user_id"), "research_topics", ["user_id"], unique=False)

    op.create_table(
        "viewpoint_topics",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("viewpoint_id", sa.Uuid(), nullable=False),
        sa.Column("topic_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_by", sa.String(length=16), nullable=False, server_default="ai"),
        sa.Column("excluded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["research_topics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["viewpoint_id"], ["viewpoints.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "viewpoint_id", "topic_id", name="uq_viewpoint_topic"),
    )
    op.create_index(op.f("ix_viewpoint_topics_user_id"), "viewpoint_topics", ["user_id"], unique=False)
    op.create_index(op.f("ix_viewpoint_topics_viewpoint_id"), "viewpoint_topics", ["viewpoint_id"], unique=False)
    op.create_index(op.f("ix_viewpoint_topics_topic_id"), "viewpoint_topics", ["topic_id"], unique=False)
    op.create_index(
        "ix_viewpoint_topics_user_topic_active",
        "viewpoint_topics",
        ["user_id", "topic_id", "excluded"],
        unique=False,
    )

    with op.batch_alter_table("analyses") as batch_op:
        batch_op.add_column(sa.Column("core_takeaway", sa.Text(), nullable=True))

    op.execute(
        sa.text(
            "UPDATE jobs SET status = 'cancelled', last_error = '今日简报功能已下线' "
            "WHERE kind = 'brief' AND status = 'queued'"
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("analyses") as batch_op:
        batch_op.drop_column("core_takeaway")

    op.drop_index("ix_viewpoint_topics_user_topic_active", table_name="viewpoint_topics")
    op.drop_index(op.f("ix_viewpoint_topics_topic_id"), table_name="viewpoint_topics")
    op.drop_index(op.f("ix_viewpoint_topics_viewpoint_id"), table_name="viewpoint_topics")
    op.drop_index(op.f("ix_viewpoint_topics_user_id"), table_name="viewpoint_topics")
    op.drop_table("viewpoint_topics")

    op.drop_index(op.f("ix_research_topics_user_id"), table_name="research_topics")
    op.drop_table("research_topics")

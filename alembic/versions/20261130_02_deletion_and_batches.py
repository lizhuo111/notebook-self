"""add soft deletion and ingestion batches

Revision ID: 20261130_02
Revises: 20261126_01
Create Date: 2026-11-30 15:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261130_02"
down_revision: Union[str, None] = "20261126_01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ingestion_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("previous_sync_cursor", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["subscription_id"], ["subscriptions.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ingestion_batches_status"), "ingestion_batches", ["status"], unique=False)
    op.create_index(op.f("ix_ingestion_batches_subscription_id"), "ingestion_batches", ["subscription_id"], unique=False)
    op.create_index(op.f("ix_ingestion_batches_user_id"), "ingestion_batches", ["user_id"], unique=False)

    with op.batch_alter_table("library_items") as batch_op:
        batch_op.add_column(sa.Column("batch_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key("fk_library_items_batch_id", "ingestion_batches", ["batch_id"], ["id"])
        batch_op.create_index(op.f("ix_library_items_batch_id"), ["batch_id"], unique=False)
        batch_op.create_index(op.f("ix_library_items_deleted_at"), ["deleted_at"], unique=False)

    with op.batch_alter_table("jobs") as batch_op:
        batch_op.add_column(sa.Column("batch_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key("fk_jobs_batch_id", "ingestion_batches", ["batch_id"], ["id"])
        batch_op.create_index(op.f("ix_jobs_batch_id"), ["batch_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.drop_index(op.f("ix_jobs_batch_id"))
        batch_op.drop_constraint("fk_jobs_batch_id", type_="foreignkey")
        batch_op.drop_column("batch_id")

    with op.batch_alter_table("library_items") as batch_op:
        batch_op.drop_index(op.f("ix_library_items_deleted_at"))
        batch_op.drop_index(op.f("ix_library_items_batch_id"))
        batch_op.drop_constraint("fk_library_items_batch_id", type_="foreignkey")
        batch_op.drop_column("deleted_at")
        batch_op.drop_column("batch_id")

    op.drop_index(op.f("ix_ingestion_batches_user_id"), table_name="ingestion_batches")
    op.drop_index(op.f("ix_ingestion_batches_subscription_id"), table_name="ingestion_batches")
    op.drop_index(op.f("ix_ingestion_batches_status"), table_name="ingestion_batches")
    op.drop_table("ingestion_batches")

"""Add personal API credentials and personal provider usage tables.

Revision ID: 0002_user_credentials
Revises: 0001_initial
Create Date: 2026-12-31

Only new tables are added. Existing tables are not changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_user_credentials"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    existing = _tables()
    if "user_credentials" not in existing:
        op.create_table(
            "user_credentials",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=40), nullable=False),
            sa.Column("encrypted_key", sa.Text(), nullable=False),
            sa.Column("key_mask", sa.String(length=32), nullable=False, server_default=""),
            sa.Column("account_id", sa.String(length=200), nullable=True),
            sa.Column("model", sa.String(length=160), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="connected"),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "provider", name="uq_user_credential_provider"),
        )
        op.create_index("ix_user_credentials_user_id", "user_credentials", ["user_id"])
    if "provider_usage_events" not in existing:
        op.create_table(
            "provider_usage_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=40), nullable=False),
            sa.Column("model", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("key_source", sa.String(length=20), nullable=False, server_default="platform"),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="success"),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_provider_usage_events_user_id", "provider_usage_events", ["user_id"])


def downgrade() -> None:
    existing = _tables()
    if "provider_usage_events" in existing:
        op.drop_table("provider_usage_events")
    if "user_credentials" in existing:
        op.drop_table("user_credentials")

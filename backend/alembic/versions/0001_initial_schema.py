"""Initial NOVARYX schema (all section 12 entities).

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-28

The initial migration creates every table, index, constraint and foreign key from the
SQLAlchemy metadata so the baseline exactly matches the ORM models. Later schema
changes must be added as separate forward migrations.
"""
from alembic import op

from app.db import Base
import app.models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)

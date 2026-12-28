"""create integration credentials

Revision ID: 20261026_0004
Revises: 20261025_0003
"""

from alembic import op
import sqlalchemy as sa

revision = "20261026_0004"
down_revision = "20261025_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integration_credentials",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("business_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("key_prefix", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
        sa.CheckConstraint("length(key_hash) = 64", name="ck_integration_credentials_hash_length"),
    )
    op.create_index("ix_integration_credentials_business_id", "integration_credentials", ["business_id"])
    op.create_index("ix_integration_credentials_key_prefix", "integration_credentials", ["key_prefix"])


def downgrade() -> None:
    op.drop_index("ix_integration_credentials_key_prefix", table_name="integration_credentials")
    op.drop_index("ix_integration_credentials_business_id", table_name="integration_credentials")
    op.drop_table("integration_credentials")

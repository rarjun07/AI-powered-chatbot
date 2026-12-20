"""Store explicit administrator grants.

Revision ID: 0006_admin_provisioning
Revises: 0005_admin_analytics
"""

from alembic import op
import sqlalchemy as sa


revision = "0006_admin_provisioning"
down_revision = "0005_admin_analytics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Leave existing rows NULL. No account is silently promoted or rewritten;
    # operators explicitly provision the intended admins after migration.
    op.add_column("users", sa.Column("admin_granted", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "admin_granted")

"""Store AI response metrics and index analytics time windows.

Revision ID: 0005_admin_analytics
Revises: 0004_category_filter_index
"""

from alembic import op
import sqlalchemy as sa


revision = "0005_admin_analytics"
down_revision = "0004_category_filter_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("response_time_ms", sa.Integer(), nullable=True))
    op.add_column(
        "messages",
        sa.Column("served_from_cache", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index("ix_users_created_at", "users", ["created_at"])
    op.create_index("ix_conversations_created_at", "conversations", ["created_at"])
    op.create_index("ix_messages_created_at", "messages", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_messages_created_at", table_name="messages")
    op.drop_index("ix_conversations_created_at", table_name="conversations")
    op.drop_index("ix_users_created_at", table_name="users")
    op.drop_column("messages", "served_from_cache")
    op.drop_column("messages", "response_time_ms")

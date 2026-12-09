"""Index category-filtered conversation history.

Revision ID: 0004_category_filter_index
Revises: 0003_personalization
"""

from alembic import op


revision = "0004_category_filter_index"
down_revision = "0003_personalization"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_conversations_user_category_updated",
        "conversations",
        ["user_id", "category", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_conversations_user_category_updated", table_name="conversations")

"""Add user preferences, chat categories, and response ratings.

Revision ID: 0003_personalization
Revises: 0002_message_history_index
"""

from alembic import op
import sqlalchemy as sa


revision = "0003_personalization"
down_revision = "0002_message_history_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("preferred_chatbot_name", sa.String(length=40), server_default="Nova", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("theme_mode", sa.String(length=10), server_default="light", nullable=False),
    )
    op.create_check_constraint("ck_users_theme_mode", "users", "theme_mode IN ('light', 'dark')")
    op.add_column(
        "conversations",
        sa.Column("category", sa.String(length=20), server_default="casual", nullable=False),
    )
    op.create_check_constraint(
        "ck_conversations_category",
        "conversations",
        "category IN ('casual', 'professional', 'creative')",
    )
    op.add_column("messages", sa.Column("rating", sa.Integer(), nullable=True))
    op.add_column("messages", sa.Column("feedback", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_messages_rating_range",
        "messages",
        "rating IS NULL OR (rating >= 1 AND rating <= 5)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_messages_rating_range", "messages", type_="check")
    op.drop_column("messages", "feedback")
    op.drop_column("messages", "rating")
    op.drop_constraint("ck_conversations_category", "conversations", type_="check")
    op.drop_column("conversations", "category")
    op.drop_constraint("ck_users_theme_mode", "users", type_="check")
    op.drop_column("users", "theme_mode")
    op.drop_column("users", "preferred_chatbot_name")

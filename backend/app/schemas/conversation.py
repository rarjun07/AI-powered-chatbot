from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.schemas.common import ORMModel


class ConversationCreate(ORMModel):
    title: str = Field(default="New conversation", min_length=1, max_length=160)
    category: Literal["casual", "professional", "creative"] = "casual"

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Conversation title cannot be blank.")
        return cleaned


class ConversationRead(ORMModel):
    id: UUID
    user_id: UUID
    title: str
    category: Literal["casual", "professional", "creative"] = "casual"
    created_at: datetime
    updated_at: datetime


class MessageRead(ORMModel):
    id: UUID
    conversation_id: UUID
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    rating: int | None = None
    feedback: str | None = None


class ConversationDetail(ConversationRead):
    messages: list[MessageRead]
    has_more_messages: bool = False

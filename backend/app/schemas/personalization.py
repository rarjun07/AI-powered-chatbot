from typing import Literal

from pydantic import Field, field_validator

from app.schemas.common import ORMModel


class PreferencesUpdate(ORMModel):
    preferred_chatbot_name: str = Field(min_length=1, max_length=40)
    theme_mode: Literal["light", "dark"] = "light"

    @field_validator("preferred_chatbot_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Chatbot name cannot be blank.")
        return cleaned


class ConversationCategoryUpdate(ORMModel):
    category: Literal["casual", "professional", "creative"]


class MessageFeedbackUpdate(ORMModel):
    rating: int = Field(ge=1, le=5)
    feedback: str | None = Field(default=None, max_length=1000)

    @field_validator("feedback")
    @classmethod
    def clean_feedback(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

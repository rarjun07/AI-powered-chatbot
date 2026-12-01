from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.conversation import MessageRead


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=12000)

    @field_validator("content")
    @classmethod
    def trim_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be blank.")
        return cleaned


class ChatTurnResponse(BaseModel):
    user_message: MessageRead
    assistant_message: MessageRead


class SendLiveMessageRequest(SendMessageRequest):
    request_id: UUID | None = None

from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import CurrentUser, DatabaseSession
from app.db.diagnostics import log_database_failure
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User
from app.schemas.common import UserRead
from app.schemas.conversation import MessageRead
from app.schemas.personalization import (
    ConversationCategoryUpdate,
    MessageFeedbackUpdate,
    PreferencesUpdate,
)

router = APIRouter(tags=["personalization"])


@router.get("/preferences", response_model=UserRead)
def get_preferences(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.put("/preferences", response_model=UserRead)
def update_preferences(
    payload: PreferencesUpdate,
    user: CurrentUser,
    db: DatabaseSession,
) -> UserRead:
    user.preferred_chatbot_name = payload.preferred_chatbot_name
    user.theme_mode = payload.theme_mode
    try:
        db.commit()
        db.refresh(user)
    except SQLAlchemyError as error:
        log_database_failure("update_preferences", error)
        db.rollback()
        raise HTTPException(status_code=503, detail="The database is temporarily unavailable.") from None
    return UserRead.model_validate(user)


@router.patch("/conversations/{conversation_id}", response_model=ConversationCategoryUpdate)
def update_conversation_category(
    conversation_id: UUID,
    payload: ConversationCategoryUpdate,
    user: CurrentUser,
    db: DatabaseSession,
) -> ConversationCategoryUpdate:
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.id,
        )
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    conversation.category = payload.category
    try:
        db.commit()
    except SQLAlchemyError as error:
        log_database_failure("update_conversation_category", error)
        db.rollback()
        raise HTTPException(status_code=503, detail="The database is temporarily unavailable.") from None
    return ConversationCategoryUpdate(category=conversation.category)


@router.put("/conversations/{conversation_id}/messages/{message_id}/feedback", response_model=MessageRead)
def rate_assistant_message(
    conversation_id: UUID,
    message_id: UUID,
    payload: MessageFeedbackUpdate,
    user: CurrentUser,
    db: DatabaseSession,
) -> MessageRead:
    message = db.scalar(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
            Conversation.user_id == user.id,
        )
    )
    if message is None:
        raise HTTPException(status_code=404, detail="Assistant message not found.")
    message.rating = payload.rating
    message.feedback = payload.feedback
    try:
        db.commit()
        db.refresh(message)
    except SQLAlchemyError as error:
        log_database_failure("rate_assistant_message", error)
        db.rollback()
        raise HTTPException(status_code=503, detail="The database is temporarily unavailable.") from None
    return MessageRead.model_validate(message)

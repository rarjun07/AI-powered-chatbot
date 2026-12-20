from datetime import datetime, timedelta, timezone
from time import perf_counter
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.diagnostics import log_database_failure
from app.core.rate_limit import enforce_chat_rate_limit
from app.core.response_cache import response_cache
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.chat import ChatTurnResponse
from app.schemas.conversation import MessageRead
from app.services.ai import (
    AIConfigurationError,
    AIProviderError,
    AIProviderRateLimitError,
    AIProviderTimeoutError,
    generate_reply,
)


def conversation_turn_query(user_id: UUID, conversation_id: UUID):
    """Lock only the owned conversation and reject overlapping turns immediately."""
    return (
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        .with_for_update(nowait=True, of=Conversation)
    )


def is_conversation_turn_conflict(error: SQLAlchemyError) -> bool:
    """Recognize PostgreSQL's lock-not-available response without exposing it."""
    original_error = getattr(error, "orig", None)
    sqlstate = getattr(original_error, "sqlstate", None) or getattr(original_error, "pgcode", None)
    return sqlstate == "55P03"


def _turn_timestamp(db: Session) -> datetime:
    if db.get_bind().dialect.name == "postgresql":
        timestamp = db.scalar(select(func.clock_timestamp()))
        if timestamp is not None:
            return timestamp
    return datetime.now(timezone.utc)


def create_chat_turn(
    db: Session,
    user_id: UUID,
    conversation_id: UUID,
    content: str,
) -> ChatTurnResponse:
    try:
        conversation = db.scalar(conversation_turn_query(user_id, conversation_id))
    except SQLAlchemyError as error:
        if is_conversation_turn_conflict(error):
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="A turn is already in progress for this conversation. Please try again.",
            ) from None
        raise
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    category_guidance = {
        "casual": "Use a friendly, relaxed conversational tone.",
        "professional": "Use a polished, concise, professional tone.",
        "creative": "Use an imaginative, expressive tone and offer original ideas.",
    }
    if not get_settings().openai_api_key:
        raise HTTPException(
            status_code=503,
            detail="AI chat is not configured. Set OPENAI_API_KEY in the local .env file.",
        )
    enforce_chat_rate_limit(user_id)

    recent_messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(20)
        ).all()
    )
    recent_messages.reverse()
    model_input = [
        {"role": "developer", "content": f"You are a helpful AI assistant. Give clear, accurate, and concise answers. {category_guidance[conversation.category]}"},
        *({"role": message.role, "content": message.content} for message in recent_messages),
        {"role": "user", "content": content},
    ]

    turn_started_at = _turn_timestamp(db)
    settings = get_settings()
    response_started = perf_counter()
    cached_reply = response_cache.get(user_id, settings.openai_model, model_input)
    try:
        reply = cached_reply if cached_reply is not None else generate_reply(model_input)
    except AIConfigurationError:
        raise HTTPException(
            status_code=503,
            detail="AI chat is not configured. Set OPENAI_API_KEY in the local .env file.",
        ) from None
    except AIProviderTimeoutError:
        raise HTTPException(
            status_code=504,
            detail="The AI service took too long to respond. Please try again.",
        ) from None
    except AIProviderRateLimitError:
        raise HTTPException(
            status_code=503,
            detail="The AI service is busy. Please try again shortly.",
            headers={"Retry-After": "5"},
        ) from None
    except AIProviderError:
        raise HTTPException(
            status_code=502,
            detail="The AI service could not complete the request. Please try again.",
        ) from None
    if cached_reply is None:
        response_cache.put(user_id, settings.openai_model, model_input, reply)
    response_time_ms = max(0, round((perf_counter() - response_started) * 1000))

    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=content,
        created_at=turn_started_at,
    )
    assistant_message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=reply,
        response_time_ms=response_time_ms,
        served_from_cache=cached_reply is not None,
        created_at=turn_started_at + timedelta(microseconds=1),
    )
    conversation.updated_at = turn_started_at + timedelta(microseconds=1)
    db.add_all([user_message, assistant_message])
    try:
        db.commit()
        db.refresh(user_message)
        db.refresh(assistant_message)
    except SQLAlchemyError as error:
        log_database_failure("persist_chat_turn", error)
        db.rollback()
        raise HTTPException(status_code=503, detail="The database is temporarily unavailable.") from None

    return ChatTurnResponse(
        user_message=MessageRead.model_validate(user_message),
        assistant_message=MessageRead.model_validate(assistant_message),
    )

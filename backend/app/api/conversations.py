from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import CurrentUser, DatabaseSession
from app.core.config import get_settings
from app.core.rate_limit import enforce_chat_rate_limit
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.chat import ChatTurnResponse, SendMessageRequest
from app.schemas.conversation import ConversationCreate, ConversationDetail, ConversationRead, MessageRead
from app.services.ai import (
    AIConfigurationError,
    AIProviderError,
    AIProviderRateLimitError,
    AIProviderTimeoutError,
    generate_reply,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    user: CurrentUser,
    db: DatabaseSession,
) -> Conversation:
    conversation = Conversation(user_id=user.id, title=payload.title.strip())
    db.add(conversation)
    try:
        db.commit()
        db.refresh(conversation)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="The database is temporarily unavailable.") from None
    return conversation


@router.get("", response_model=list[ConversationRead])
def list_conversations(
    user: CurrentUser,
    db: DatabaseSession,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[Conversation]:
    statement = (
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(statement).all())


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    message_limit: int = Query(default=100, ge=1, le=200),
    message_offset: int = Query(default=0, ge=0),
) -> ConversationDetail:
    statement = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.user_id == user.id,
    )
    conversation = db.scalar(statement)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(message_limit + 1)
            .offset(message_offset)
        ).all()
    )
    has_more_messages = len(messages) > message_limit
    messages = messages[:message_limit]
    messages.reverse()
    return ConversationDetail(
        id=conversation.id,
        user_id=conversation.user_id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[MessageRead.model_validate(message) for message in messages],
        has_more_messages=has_more_messages,
    )


@router.post("/{conversation_id}/messages", response_model=ChatTurnResponse)
def send_message(
    conversation_id: UUID,
    payload: SendMessageRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> ChatTurnResponse:
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.id,
        )
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if not get_settings().openai_api_key:
        raise HTTPException(
            status_code=503,
            detail="AI chat is not configured. Set OPENAI_API_KEY in the local .env file.",
        )
    enforce_chat_rate_limit(user.id)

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
        {"role": "developer", "content": "You are a helpful AI assistant. Give clear, accurate, and concise answers."},
        *({"role": message.role, "content": message.content} for message in recent_messages),
        {"role": "user", "content": payload.content},
    ]

    try:
        reply = generate_reply(model_input)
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

    turn_started_at = datetime.now(timezone.utc)
    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=payload.content,
        created_at=turn_started_at,
    )
    assistant_message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=reply,
        created_at=turn_started_at + timedelta(microseconds=1),
    )
    conversation.updated_at = turn_started_at + timedelta(microseconds=1)
    db.add_all([user_message, assistant_message])
    try:
        db.commit()
        db.refresh(user_message)
        db.refresh(assistant_message)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="The database is temporarily unavailable.") from None

    return ChatTurnResponse(
        user_message=MessageRead.model_validate(user_message),
        assistant_message=MessageRead.model_validate(assistant_message),
    )

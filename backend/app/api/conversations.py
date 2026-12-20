from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import CurrentUser, DatabaseSession
from app.db.diagnostics import log_database_failure
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.chat import ChatTurnResponse, SendMessageRequest
from app.schemas.conversation import ConversationCreate, ConversationDetail, ConversationRead, MessageRead
from app.services.chat import create_chat_turn


router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    user: CurrentUser,
    db: DatabaseSession,
) -> Conversation:
    conversation = Conversation(user_id=user.id, title=payload.title.strip(), category=payload.category)
    db.add(conversation)
    try:
        db.commit()
        db.refresh(conversation)
    except SQLAlchemyError as error:
        log_database_failure("create_conversation", error)
        db.rollback()
        raise HTTPException(status_code=503, detail="The database is temporarily unavailable.") from None
    return conversation


@router.get("", response_model=list[ConversationRead])
def list_conversations(
    user: CurrentUser,
    db: DatabaseSession,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    category: Literal["casual", "professional", "creative"] | None = None,
) -> list[Conversation]:
    statement = select(Conversation).where(Conversation.user_id == user.id)
    if category is not None:
        statement = statement.where(Conversation.category == category)
    statement = (
        statement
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
        category=conversation.category,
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
    return create_chat_turn(db, user.id, conversation_id, payload.content)

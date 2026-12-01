from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DatabaseSession
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.chat import ChatTurnResponse, SendMessageRequest
from app.schemas.conversation import ConversationCreate, ConversationDetail, ConversationRead, MessageRead
from app.services.ai import AIConfigurationError, AIProviderError, generate_reply

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    user: CurrentUser,
    db: DatabaseSession,
) -> Conversation:
    conversation = Conversation(user_id=user.id, title=payload.title.strip())
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


@router.get("", response_model=list[ConversationRead])
def list_conversations(user: CurrentUser, db: DatabaseSession) -> list[Conversation]:
    statement = (
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
    )
    return list(db.scalars(statement).all())


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> Conversation:
    statement = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
    )
    conversation = db.scalar(statement)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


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

    recent_messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc())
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
    except AIProviderError:
        raise HTTPException(
            status_code=502,
            detail="The AI service could not complete the request. Please try again.",
        ) from None

    user_message = Message(conversation_id=conversation.id, role="user", content=payload.content)
    assistant_message = Message(conversation_id=conversation.id, role="assistant", content=reply)
    conversation.updated_at = datetime.now(timezone.utc)
    db.add_all([user_message, assistant_message])
    db.commit()
    db.refresh(user_message)
    db.refresh(assistant_message)

    return ChatTurnResponse(
        user_message=MessageRead.model_validate(user_message),
        assistant_message=MessageRead.model_validate(assistant_message),
    )

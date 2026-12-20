import asyncio
from datetime import datetime, timezone

import jwt
from collections import defaultdict
from uuid import UUID, uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.exceptions import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_user_from_token
from app.core.config import get_settings
from app.db.diagnostics import log_database_failure
from app.db.session import SessionLocal
from app.models.conversation import Conversation
from app.schemas.chat import SendLiveMessageRequest
from app.services.chat import create_chat_turn

router = APIRouter(tags=["live chat"])


class ChatConnectionManager:
    def __init__(self) -> None:
        self.connections: dict[UUID, set[WebSocket]] = defaultdict(set)

    async def connect(self, conversation_id: UUID, websocket: WebSocket) -> None:
        self.connections[conversation_id].add(websocket)

    def disconnect(self, conversation_id: UUID, websocket: WebSocket) -> None:
        sockets = self.connections.get(conversation_id)
        if sockets is None:
            return
        sockets.discard(websocket)
        if not sockets:
            self.connections.pop(conversation_id, None)

    async def broadcast(self, conversation_id: UUID, message: dict[str, object]) -> None:
        sockets = tuple(self.connections.get(conversation_id, ()))
        failed: list[WebSocket] = []
        for socket in sockets:
            try:
                await socket.send_json(message)
            except (OSError, RuntimeError, WebSocketDisconnect):
                failed.append(socket)
        for socket in failed:
            self.disconnect(conversation_id, socket)


manager = ChatConnectionManager()


def run_chat_turn(user_id: UUID, conversation_id: UUID, content: str):
    with SessionLocal() as db:
        return create_chat_turn(db, user_id, conversation_id, content)


def verify_conversation_access(token: str, conversation_id: UUID) -> UUID:
    """Authenticate and authorize a socket while owning a short-lived DB session."""
    with SessionLocal() as db:
        user = get_user_from_token(token, db)
        conversation = db.scalar(
            select(Conversation.id).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user.id,
            )
        )
        if conversation is None:
            raise HTTPException(status_code=403, detail="Conversation access denied.")
        return user.id


@router.websocket("/api/conversations/{conversation_id}/live")
async def live_conversation(websocket: WebSocket, conversation_id: UUID) -> None:
    origin = websocket.headers.get("origin")
    if origin and origin.rstrip("/") not in get_settings().cors_origins:
        await websocket.close(code=4403, reason="Origin is not allowed.")
        return
    await websocket.accept()
    try:
        try:
            authentication = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        except (TimeoutError, ValueError):
            await websocket.close(code=4401, reason="Authentication is required.")
            return

        if not isinstance(authentication, dict):
            await websocket.close(code=4401, reason="Authentication is required.")
            return
        token = authentication.get("token")
        if authentication.get("type") != "authenticate" or not isinstance(token, str) or not token:
            await websocket.close(code=4401, reason="Authentication is required.")
            return

        try:
            user_id = await run_in_threadpool(verify_conversation_access, token, conversation_id)
        except HTTPException as error:
            if error.status_code == 401:
                await websocket.close(code=4401, reason="Invalid or expired token.")
            else:
                await websocket.close(code=4403, reason="Conversation access denied.")
            return
        except SQLAlchemyError as error:
            log_database_failure("websocket_authentication", error)
            await websocket.close(code=1013, reason="Database temporarily unavailable.")
            return

        settings = get_settings()
        token_payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        token_expires_at = datetime.fromtimestamp(token_payload["exp"], timezone.utc)

        await manager.connect(conversation_id, websocket)
        await websocket.send_json({"type": "ready", "conversation_id": str(conversation_id)})

        while True:
            remaining_seconds = (token_expires_at - datetime.now(timezone.utc)).total_seconds()
            if remaining_seconds <= 0:
                await websocket.close(code=4401, reason="Session expired. Reconnect after signing in again.")
                return
            try:
                packet = await asyncio.wait_for(websocket.receive_json(), timeout=remaining_seconds)
            except TimeoutError:
                await websocket.close(code=4401, reason="Session expired. Reconnect after signing in again.")
                return
            except ValueError:
                await websocket.send_json({"type": "error", "status": 400, "detail": "Send a valid JSON message."})
                continue

            if not isinstance(packet, dict) or packet.get("type") != "message":
                await websocket.send_json({"type": "error", "status": 400, "detail": "Expected a message event."})
                continue

            try:
                request = SendLiveMessageRequest.model_validate(packet)
                turn = await run_in_threadpool(run_chat_turn, user_id, conversation_id, request.content)
            except ValidationError as error:
                detail = error.errors()[0].get("msg", "Message is invalid.")
                await websocket.send_json({"type": "error", "status": 422, "detail": detail})
                continue
            except HTTPException as error:
                await websocket.send_json(
                    {
                        "type": "error",
                        "status": error.status_code,
                        "detail": error.detail,
                        "retry_after": error.headers.get("Retry-After") if error.headers else None,
                    }
                )
                continue
            except SQLAlchemyError as error:
                log_database_failure("websocket_chat_turn", error)
                await websocket.send_json(
                    {"type": "error", "status": 503, "detail": "The database is temporarily unavailable."}
                )
                continue

            await manager.broadcast(
                conversation_id,
                {
                    "type": "message",
                    "request_id": str(request.request_id or uuid4()),
                    "data": turn.model_dump(mode="json"),
                },
            )
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(conversation_id, websocket)

from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Query
from sqlalchemy import case, distinct, func, select

from app.api.deps import CurrentAdmin, DatabaseSession
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User
from app.schemas.admin import AdminAnalytics, DailyUsage

router = APIRouter(prefix="/admin", tags=["admin analytics"])


def _day_key(value: date | str) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


@router.get("/analytics", response_model=AdminAnalytics)
def get_analytics(
    admin: CurrentAdmin,
    db: DatabaseSession,
    days: int = Query(default=7, ge=7, le=30),
) -> AdminAnalytics:
    today = datetime.now(timezone.utc).date()
    first_day = today - timedelta(days=days - 1)
    since = datetime.combine(first_day, time.min, tzinfo=timezone.utc)

    total_users = db.scalar(select(func.count(User.id))) or 0
    new_users = db.scalar(select(func.count(User.id)).where(User.created_at >= since)) or 0
    total_conversations = db.scalar(select(func.count(Conversation.id))) or 0
    new_conversations = db.scalar(
        select(func.count(Conversation.id)).where(Conversation.created_at >= since)
    ) or 0
    total_messages = db.scalar(select(func.count(Message.id))) or 0
    messages_in_period = db.scalar(
        select(func.count(Message.id)).where(Message.created_at >= since)
    ) or 0
    active_users = db.scalar(
        select(func.count(distinct(Conversation.user_id)))
        .join(Message, Message.conversation_id == Conversation.id)
        .where(Message.created_at >= since)
    ) or 0
    average_response_ms = db.scalar(
        select(
            func.avg(
                case(
                    (Message.served_from_cache.is_(False), Message.response_time_ms),
                    else_=None,
                )
            )
        ).where(Message.role == "assistant", Message.created_at >= since)
    )
    cache_hits = db.scalar(
        select(func.count(Message.id)).where(
            Message.role == "assistant",
            Message.served_from_cache.is_(True),
            Message.created_at >= since,
        )
    ) or 0
    rated_responses = db.scalar(
        select(func.count(Message.id)).where(
            Message.role == "assistant",
            Message.rating.is_not(None),
            Message.created_at >= since,
        )
    ) or 0
    average_rating = db.scalar(
        select(func.avg(Message.rating)).where(
            Message.role == "assistant",
            Message.rating.is_not(None),
            Message.created_at >= since,
        )
    )

    users_by_day = {
        _day_key(day): count
        for day, count in db.execute(
            select(func.date(User.created_at), func.count(User.id))
            .where(User.created_at >= since)
            .group_by(func.date(User.created_at))
        )
    }
    conversations_by_day = {
        _day_key(day): count
        for day, count in db.execute(
            select(func.date(Conversation.created_at), func.count(Conversation.id))
            .where(Conversation.created_at >= since)
            .group_by(func.date(Conversation.created_at))
        )
    }
    messages_by_day = {
        _day_key(day): count
        for day, count in db.execute(
            select(func.date(Message.created_at), func.count(Message.id))
            .where(Message.created_at >= since)
            .group_by(func.date(Message.created_at))
        )
    }
    active_by_day = {
        _day_key(day): count
        for day, count in db.execute(
            select(func.date(Message.created_at), func.count(distinct(Conversation.user_id)))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.created_at >= since)
            .group_by(func.date(Message.created_at))
        )
    }
    daily_usage = [
        DailyUsage(
            date=day,
            new_users=users_by_day.get(day, 0),
            conversations=conversations_by_day.get(day, 0),
            messages=messages_by_day.get(day, 0),
            active_users=active_by_day.get(day, 0),
        )
        for day in (first_day + timedelta(days=offset) for offset in range(days))
    ]

    return AdminAnalytics(
        period_days=days,
        generated_at=datetime.now(timezone.utc),
        total_users=total_users,
        new_users=new_users,
        total_conversations=total_conversations,
        new_conversations=new_conversations,
        total_messages=total_messages,
        messages_in_period=messages_in_period,
        active_users=active_users,
        average_ai_response_ms=round(float(average_response_ms), 1) if average_response_ms is not None else None,
        cache_hits=cache_hits,
        rated_responses=rated_responses,
        average_rating=round(float(average_rating), 2) if average_rating is not None else None,
        daily_usage=daily_usage,
    )

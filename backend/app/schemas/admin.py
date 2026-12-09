from datetime import date, datetime

from pydantic import BaseModel


class DailyUsage(BaseModel):
    date: date
    new_users: int
    conversations: int
    messages: int
    active_users: int


class AdminAnalytics(BaseModel):
    period_days: int
    generated_at: datetime
    total_users: int
    new_users: int
    total_conversations: int
    new_conversations: int
    total_messages: int
    messages_in_period: int
    active_users: int
    average_ai_response_ms: float | None
    cache_hits: int
    rated_responses: int
    average_rating: float | None
    daily_usage: list[DailyUsage]

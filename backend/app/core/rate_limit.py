from collections import defaultdict, deque
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import HTTPException

from app.core.config import get_settings

_requests_by_user: dict[UUID, deque[float]] = defaultdict(deque)
_lock = Lock()


def enforce_chat_rate_limit(user_id: UUID) -> None:
    settings = get_settings()
    limit = settings.ai_chat_rate_limit_per_minute
    window_seconds = 60
    now = monotonic()
    retry_after = 0

    with _lock:
        requests = _requests_by_user[user_id]
        cutoff = now - window_seconds
        while requests and requests[0] <= cutoff:
            requests.popleft()

        if len(requests) >= limit:
            retry_after = max(1, int(requests[0] + window_seconds - now + 0.999))
        else:
            requests.append(now)

        if len(_requests_by_user) > 4096:
            stale_users = [
                key for key, timestamps in _requests_by_user.items()
                if not timestamps or timestamps[-1] <= cutoff
            ]
            for key in stale_users:
                _requests_by_user.pop(key, None)
            if len(_requests_by_user) > 4096:
                oldest_user = min(_requests_by_user, key=lambda key: _requests_by_user[key][-1])
                _requests_by_user.pop(oldest_user, None)

    if retry_after:
        raise HTTPException(
            status_code=429,
            detail=f"Chat limit reached. Try again in about {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

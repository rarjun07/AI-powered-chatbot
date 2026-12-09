from collections import defaultdict, deque
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

from app.core.config import get_settings

_attempts_by_ip: dict[str, deque[float]] = defaultdict(deque)
_lock = Lock()


def enforce_auth_rate_limit(request: Request) -> None:
    """Limit login and signup attempts by the direct client IP."""
    client_ip = request.client.host if request.client else "unknown"
    now = monotonic()
    retry_after = 0
    with _lock:
        attempts = _attempts_by_ip[client_ip]
        cutoff = now - 60
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        limit = get_settings().auth_rate_limit_per_minute
        if len(attempts) >= limit:
            retry_after = max(1, int(attempts[0] + 60 - now + 0.999))
        else:
            attempts.append(now)
        if len(_attempts_by_ip) > 4096:
            for ip, timestamps in list(_attempts_by_ip.items()):
                if not timestamps or timestamps[-1] <= cutoff:
                    _attempts_by_ip.pop(ip, None)
            if len(_attempts_by_ip) > 4096:
                oldest_ip = min(_attempts_by_ip, key=lambda ip: _attempts_by_ip[ip][-1])
                _attempts_by_ip.pop(oldest_ip, None)

    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many authentication attempts. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )

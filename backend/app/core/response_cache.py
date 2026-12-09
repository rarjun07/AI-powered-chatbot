import hashlib
import json
from collections import OrderedDict
from threading import Lock
from time import monotonic
from uuid import UUID


class AIResponseCache:
    """Small process-local TTL cache for identical prompts from the same account."""

    def __init__(self, max_entries: int = 512, ttl_seconds: int = 60) -> None:
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._entries: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._lock = Lock()

    @staticmethod
    def _key(user_id: UUID, model: str, prompt: list[dict[str, str]]) -> str:
        encoded = json.dumps(prompt, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        material = f"{user_id}:{model}:{encoded}".encode("utf-8")
        return hashlib.sha256(material).hexdigest()

    def get(self, user_id: UUID, model: str, prompt: list[dict[str, str]]) -> str | None:
        key = self._key(user_id, model, prompt)
        now = monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, response = entry
            if expires_at <= now:
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)
            return response

    def put(self, user_id: UUID, model: str, prompt: list[dict[str, str]], response: str) -> None:
        key = self._key(user_id, model, prompt)
        with self._lock:
            self._entries[key] = (monotonic() + self.ttl_seconds, response)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)


response_cache = AIResponseCache()

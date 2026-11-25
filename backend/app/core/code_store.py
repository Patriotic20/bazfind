"""Short-lived keys for verification codes: the code, its tries and the cooldowns.

A protocol with an in-memory default, like the availability cache, so the suite
runs without Redis. Deployed, it is Redis — a code sent by one worker must be
checkable by another, and a restart must not reset the send limits.
"""

import time
from typing import Protocol

from app.core.redis import get_redis


class CodeStore(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def incr(self, key: str, ttl_seconds: int) -> int:
        """Count up; the window starts with the first count."""
        ...

    async def ttl(self, key: str) -> int:
        """Seconds left, or 0 when the key is gone."""
        ...


class InMemoryCodeStore:
    def __init__(self) -> None:
        self._entries: dict[str, tuple[float, str]] = {}

    def _live(self, key: str) -> tuple[float, str] | None:
        entry = self._entries.get(key)
        if entry is None or entry[0] < time.monotonic():
            self._entries.pop(key, None)
            return None
        return entry

    async def get(self, key: str) -> str | None:
        entry = self._live(key)
        return entry[1] if entry else None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._entries[key] = (time.monotonic() + ttl_seconds, value)

    async def delete(self, key: str) -> None:
        self._entries.pop(key, None)

    async def incr(self, key: str, ttl_seconds: int) -> int:
        entry = self._live(key)
        if entry is None:
            self._entries[key] = (time.monotonic() + ttl_seconds, "1")
            return 1
        count = int(entry[1]) + 1
        self._entries[key] = (entry[0], str(count))
        return count

    async def ttl(self, key: str) -> int:
        entry = self._live(key)
        return max(0, round(entry[0] - time.monotonic())) if entry else 0


class RedisCodeStore:
    async def get(self, key: str) -> str | None:
        value = await get_redis().get(key)
        return value if isinstance(value, str) else None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        await get_redis().set(key, value, ex=ttl_seconds)

    async def delete(self, key: str) -> None:
        await get_redis().delete(key)

    async def incr(self, key: str, ttl_seconds: int) -> int:
        client = get_redis()
        count = int(await client.incr(key))
        if count == 1:
            await client.expire(key, ttl_seconds)
        return count

    async def ttl(self, key: str) -> int:
        return max(0, int(await get_redis().ttl(key)))


_store: CodeStore = InMemoryCodeStore()


def get_code_store() -> CodeStore:
    return _store


def set_code_store(store: CodeStore) -> None:
    global _store
    _store = store

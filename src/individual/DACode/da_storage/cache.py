from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any

import redis

_LOG = logging.getLogger(__name__)


class DashboardCache:
    """Redis stores disposable dashboard responses; PostgreSQL stays authoritative."""

    VERSION_KEY = "isfeedbank:da:dashboard:version"

    def __init__(self, url: str | None = None, ttl_seconds: int | None = None) -> None:
        self.client = redis.Redis.from_url(
            url or os.environ.get("REDIS_URL", "redis://127.0.0.1:56379/0"),
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else int(os.environ.get("DA_CACHE_TTL_SECONDS", "300"))
        if self.ttl_seconds < 1:
            raise ValueError("DA_CACHE_TTL_SECONDS must be positive")

    @staticmethod
    def _key(key: str) -> str:
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    def get(self, key: str) -> dict[str, Any] | None:
        try:
            version = self.client.get(self.VERSION_KEY) or "1"
            encoded = self.client.get(f"isfeedbank:da:dashboard:v{version}:{self._key(key)}")
            value = json.loads(encoded) if encoded else None
            return value if isinstance(value, dict) else None
        except (redis.RedisError, json.JSONDecodeError):
            _LOG.warning("Redis dashboard read failed; falling back to PostgreSQL", exc_info=True)
            return None

    def set(self, key: str, value: dict[str, Any]) -> None:
        try:
            version = self.client.get(self.VERSION_KEY) or "1"
            self.client.setex(
                f"isfeedbank:da:dashboard:v{version}:{self._key(key)}",
                self.ttl_seconds,
                json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            )
        except (redis.RedisError, TypeError, ValueError):
            _LOG.warning("Redis dashboard write failed; PostgreSQL result is still available", exc_info=True)

    def invalidate(self) -> None:
        try:
            self.client.incr(self.VERSION_KEY)
        except redis.RedisError:
            _LOG.warning("Redis invalidation failed; old dashboard values will expire by TTL", exc_info=True)

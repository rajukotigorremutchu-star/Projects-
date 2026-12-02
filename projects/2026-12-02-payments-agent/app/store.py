"""Redis access: the human-approval queue and a short-lived cache for read-only tool results.

Falls back to an in-process fakeredis instance when REDIS_URL is not set.
"""

import json
import uuid
from datetime import datetime, timezone

import redis

from app.config import get_settings
from app.schemas import Approval

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        url = get_settings().redis_url
        if url:
            _client = redis.Redis.from_url(url, decode_responses=True)
        else:
            import fakeredis

            _client = fakeredis.FakeRedis(decode_responses=True)
    return _client


def reset_redis() -> None:
    global _client
    _client = None


# ---------- tool result cache ----------

def cache_get(key: str) -> str | None:
    return get_redis().get(f"cache:{key}")


def cache_set(key: str, value: str) -> None:
    get_redis().set(f"cache:{key}", value, ex=get_settings().cache_ttl_s)


def cache_clear() -> None:
    r = get_redis()
    for k in r.scan_iter("cache:*"):
        r.delete(k)


# ---------- approvals ----------

def create_approval(tool: str, tool_input: dict, question: str) -> Approval:
    a = Approval(id=f"apr_{uuid.uuid4().hex[:10]}", tool=tool, input=tool_input, question=question,
                 created_at=datetime.now(timezone.utc))
    save_approval(a)
    get_redis().zadd("approvals:pending", {a.id: a.created_at.timestamp()})
    return a


def save_approval(a: Approval) -> None:
    get_redis().set(f"approval:{a.id}", a.model_dump_json(), ex=get_settings().approval_ttl_s)
    if a.status != "pending":
        get_redis().zrem("approvals:pending", a.id)


def get_approval(approval_id: str) -> Approval | None:
    raw = get_redis().get(f"approval:{approval_id}")
    return Approval.model_validate(json.loads(raw)) if raw else None


def list_pending() -> list[Approval]:
    out = []
    for aid in get_redis().zrange("approvals:pending", 0, -1):
        a = get_approval(aid)
        if a and a.status == "pending":
            out.append(a)
    return out

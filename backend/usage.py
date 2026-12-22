"""Daily usage caps and data expiry, both kept in MongoDB."""
import logging
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

import config
from auth import Caller

log = logging.getLogger("usage")

LIMIT_REPLY = (
    "This demo has reached its message limit for today, so I can't reply properly until tomorrow. "
    "If you need to talk to someone now, call or text 988 (Suicide & Crisis Lifeline, US), any time. "
    "If anyone is in immediate danger, call 911."
)


def _increment(db, key: str, now: datetime) -> int:
    doc = db["usage"].find_one_and_update(
        {"_id": key},
        {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": now + timedelta(days=2)}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return doc["count"]


def allow_turn(db, caller: Caller) -> bool:
    """Count one turn and say whether it is within every daily cap. Errors propagate, so no count means no spend."""
    now = datetime.now(timezone.utc)
    day = now.strftime("%Y-%m-%d")
    # Narrowest cap first, so one caller over their limit can't use up everyone's.
    if caller.user_id:
        caps = [(f"user:{caller.user_id}", config.DAILY_USER_LIMIT)]
    else:
        caps = [(f"guest:{caller.guest_network}", config.DAILY_GUEST_LIMIT), ("guests", config.DAILY_ALL_GUESTS_LIMIT)]
    caps.append(("total", config.DAILY_TOTAL_LIMIT))
    return all(_increment(db, f"{day}:{name}", now) <= limit for name, limit in caps)


def ensure_indexes(db) -> None:
    """TTL indexes: MongoDB deletes the documents itself once they are old enough."""
    day = 24 * 3600
    for name, field, seconds in (
        ("usage", "expires_at", 0),
        ("chat_history", "created_at", config.CHAT_RETENTION_DAYS * day),
        ("safety_events", "created_at", config.SAFETY_EVENT_RETENTION_DAYS * day),
    ):
        try:
            db[name].create_index(field, expireAfterSeconds=seconds)
        except Exception as e:
            log.error("could not create the expiry index on %s: %s", name, e)

from datetime import datetime
from typing import Final, Optional

from redis.asyncio import Redis

from app.core.constants import REDIS_KEY_PREFIX, TTL_1D

_REJECTED_KEY: Final[str] = f"{REDIS_KEY_PREFIX}remnawave_webhook_rejected_at"


async def record_webhook_rejection(redis: Redis, at: datetime) -> None:
    # the first refusal's time stays; the mark fades a day after the last one,
    # since anyone can post a badly signed request
    if not await redis.set(_REJECTED_KEY, at.isoformat(), nx=True, ex=TTL_1D):
        await redis.expire(_REJECTED_KEY, TTL_1D)


async def clear_webhook_rejection(redis: Redis) -> None:
    await redis.delete(_REJECTED_KEY)


async def read_webhook_rejection(redis: Redis) -> Optional[datetime]:
    """When the panel's webhooks started failing the signature check, with none accepted since."""
    raw = await redis.get(_REJECTED_KEY)
    return datetime.fromisoformat(raw) if raw else None

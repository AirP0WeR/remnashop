import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from enum import auto
from functools import partial
from typing import Final, Optional, TypeVar

from loguru import logger
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline

from app.core.actor import Actor, SyntheticActor, restore_actor, snapshot_actor
from app.core.constants import REDIS_KEY_PREFIX, TTL_1H, TTL_7D
from app.core.enums import UpperStrEnum
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RemnawavePanelUnavailableError,
    ValidationError,
)
from app.core.utils.time import datetime_now

BULK_JOB_ID: Final[ContextVar[Optional[str]]] = ContextVar("bulk_job_id", default=None)

LANES: Final[int] = 10
_LANE_CHUNK: Final[int] = 50
_FAILURES_KEPT: Final[int] = 100
_PANEL_RETRIES: Final[int] = 3
_PANEL_RETRY_DELAY_S: Final[float] = 5.0

_SLOT_KEY: Final[str] = f"{REDIS_KEY_PREFIX}bulk:slot"

# status changes only from one of the listed states, so a lane that read the
# job before another one failed it can't bring it back to RUNNING
_TRANSITION: Final[str] = """
local current = redis.call('HGET', KEYS[1], 'status')
for i = 4, #ARGV do
  if current == ARGV[i] then
    redis.call('HSET', KEYS[1], 'status', ARGV[1])
    if ARGV[2] ~= '' then redis.call('HSETNX', KEYS[1], ARGV[2], ARGV[3]) end
    return 1
  end
end
return 0
"""

# a redelivered final chunk must not count its lane twice; a job whose slot went
# during its last chunk may have run beside another one and ends FAILED
_FINISH_LANE: Final[str] = """
local left
if redis.call('SADD', KEYS[2], ARGV[1]) == 1 then
  redis.call('EXPIRE', KEYS[2], ARGV[3])
  left = redis.call('HINCRBY', KEYS[1], 'lanes_left', -1)
else
  left = tonumber(redis.call('HGET', KEYS[1], 'lanes_left'))
end
if left > 0 or redis.call('HGET', KEYS[1], 'status') ~= 'RUNNING' then return 0 end
local status = 'FAILED'
if redis.call('GET', KEYS[3]) == ARGV[4] then status = 'DONE' end
redis.call('HSET', KEYS[1], 'status', status, 'finished_at', ARGV[2])
return 1
"""

# absolute, never past what is already recorded: two chains of one lane reading
# the same cursor must not push it a chunk too far
_ADVANCE_CURSOR: Final[str] = """
local current = tonumber(redis.call('HGET', KEYS[1], ARGV[1]) or '0')
local target = tonumber(ARGV[2])
if target > current then redis.call('HSET', KEYS[1], ARGV[1], target) end
return math.max(current, target)
"""

# only the owner renews: a lane waking up after its slot expired must not extend
# the slot of the job started since
_RENEW_SLOT: Final[str] = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('EXPIRE', KEYS[1], ARGV[2]) end
return 0
"""

_RELEASE_SLOT: Final[str] = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end
return 0
"""

T = TypeVar("T")


class BulkJobStatus(UpperStrEnum):
    QUEUED = auto()
    RUNNING = auto()
    DONE = auto()
    FAILED = auto()
    DRY_RUN = auto()


class BulkOutcome(UpperStrEnum):
    DONE = auto()
    SKIPPED = auto()
    FAILED = auto()


class BulkJobFailureDto(BaseModel):
    id: int
    code: ErrorCode


class BulkJobDto(BaseModel):
    job_id: Optional[str]
    scope: str
    action: str
    status: BulkJobStatus
    total: int
    done: int
    skipped: int
    failed: int
    failures: list[BulkJobFailureDto]
    started_at: Optional[datetime]
    finished_at: Optional[datetime]


@dataclass(frozen=True, kw_only=True)
class BulkOutcomeResult:
    outcome: BulkOutcome
    code: Optional[ErrorCode] = None


BULK_DONE: Final[BulkOutcomeResult] = BulkOutcomeResult(outcome=BulkOutcome.DONE)


class _PanelDownError(Exception):
    """The panel stayed down mid-chunk; carries what the chunk got done and the rest as failed."""

    def __init__(self, results: dict[int, BulkOutcomeResult]) -> None:
        super().__init__()
        self.results = results


ItemHandler = Callable[[SyntheticActor, int, dict[str, object]], Awaitable[BulkOutcomeResult]]
# ids left out of its answer go one by one through the ItemHandler
BatchHandler = Callable[
    [SyntheticActor, list[int], dict[str, object]], Awaitable[dict[int, BulkOutcomeResult]]
]


def _job_key(job_id: str) -> str:
    return f"{REDIS_KEY_PREFIX}bulk:job:{job_id}"


def _lane_key(job_id: str, lane: int) -> str:
    return f"{_job_key(job_id)}:lane:{lane}"


def _taken_key(job_id: str) -> str:
    return f"{_job_key(job_id)}:taken"


def _failures_key(job_id: str) -> str:
    return f"{_job_key(job_id)}:failures"


def _lanes_done_key(job_id: str) -> str:
    return f"{_job_key(job_id)}:lanes-done"


def classify_bulk_error(error: Exception) -> BulkOutcomeResult:
    if isinstance(error, RemnawavePanelUnavailableError) or not isinstance(error, AppError):
        raise error
    if isinstance(error, (NotFoundError, ConflictError, ValidationError, PermissionDeniedError)):
        return BulkOutcomeResult(outcome=BulkOutcome.SKIPPED, code=error.code)
    return BulkOutcomeResult(outcome=BulkOutcome.FAILED, code=error.code)


def dry_run_job(scope: str, action: str, total: int) -> BulkJobDto:
    return BulkJobDto(
        job_id=None,
        scope=scope,
        action=action,
        status=BulkJobStatus.DRY_RUN,
        total=total,
        done=0,
        skipped=0,
        failed=0,
        failures=[],
        started_at=None,
        finished_at=None,
    )


async def create_bulk_job(
    redis: Redis,
    *,
    scope: str,
    action: str,
    ids: list[int],
    actor: Actor,
    params: dict[str, object],
) -> BulkJobDto:
    job_id = uuid.uuid4().hex
    if not await redis.set(_SLOT_KEY, job_id, nx=True, ex=TTL_1H):
        raise ConflictError("A bulk job is already running", code=ErrorCode.BULK_JOB_RUNNING)

    async with redis.pipeline(transaction=True) as pipe:
        pipe.hset(
            _job_key(job_id),
            mapping={
                "scope": scope,
                "action": action,
                "status": BulkJobStatus.QUEUED.value,
                "total": len(ids),
                "done": 0,
                "skipped": 0,
                "failed": 0,
                "lanes_left": LANES,
                "actor": json.dumps(snapshot_actor(actor)),
                "params": json.dumps(params),
            },
        )
        pipe.expire(_job_key(job_id), TTL_7D)
        for lane in range(LANES):
            lane_ids = ids[lane::LANES]
            if lane_ids:
                pipe.rpush(_lane_key(job_id, lane), *lane_ids)
                pipe.expire(_lane_key(job_id, lane), TTL_7D)
        await pipe.execute()
    return await read_bulk_job(redis, scope, job_id)


async def release_bulk_slot(redis: Redis, job_id: str) -> None:
    await redis.eval(_RELEASE_SLOT, 1, _SLOT_KEY, job_id)  # type: ignore[misc]


async def read_bulk_job(redis: Redis, scope: str, job_id: str) -> BulkJobDto:
    meta = await redis.hgetall(_job_key(job_id))  # type: ignore[misc]
    if not meta or meta["scope"] != scope:
        raise NotFoundError("Bulk job not found", code=ErrorCode.BULK_JOB_NOT_FOUND)
    failures = await redis.lrange(_failures_key(job_id), 0, -1)  # type: ignore[misc]
    status = BulkJobStatus(meta["status"])
    # a live job holds the slot: without it a lost lane chain would read RUNNING forever
    if status in (BulkJobStatus.QUEUED, BulkJobStatus.RUNNING) and (
        await redis.get(_SLOT_KEY) != job_id
    ):
        status = BulkJobStatus.FAILED
    return BulkJobDto(
        job_id=job_id,
        scope=meta["scope"],
        action=meta["action"],
        status=status,
        total=int(meta["total"]),
        done=int(meta["done"]),
        skipped=int(meta["skipped"]),
        failed=int(meta["failed"]),
        failures=[BulkJobFailureDto.model_validate_json(raw) for raw in failures],
        started_at=meta.get("started_at"),
        finished_at=meta.get("finished_at"),
    )


async def read_bulk_job_actor(redis: Redis, job_id: str) -> SyntheticActor:
    raw = await redis.hget(_job_key(job_id), "actor")  # type: ignore[misc]
    if raw is None:
        raise NotFoundError("Bulk job not found", code=ErrorCode.BULK_JOB_NOT_FOUND)
    return restore_actor(json.loads(raw))


async def _transition(
    redis: Redis, job_id: str, to: BulkJobStatus, time_field: str, *sources: BulkJobStatus
) -> bool:
    changed = await redis.eval(  # type: ignore[misc]
        _TRANSITION,
        1,
        _job_key(job_id),
        to.value,
        time_field,
        datetime_now().isoformat(),
        *(source.value for source in sources),
    )
    return bool(changed)


async def _fail_job(redis: Redis, scope: str, job_id: str) -> Optional[BulkJobDto]:
    failed = await _transition(
        redis,
        job_id,
        BulkJobStatus.FAILED,
        "finished_at",
        BulkJobStatus.QUEUED,
        BulkJobStatus.RUNNING,
    )
    await release_bulk_slot(redis, job_id)
    # only the lane that failed the job reports it
    return await read_bulk_job(redis, scope, job_id) if failed else None


async def _with_panel_retry(call: Callable[[], Awaitable[T]]) -> T:
    for _ in range(_PANEL_RETRIES - 1):
        try:
            return await call()
        except RemnawavePanelUnavailableError:
            await asyncio.sleep(_PANEL_RETRY_DELAY_S)
    return await call()


async def _handle_one(
    handle: ItemHandler, actor: SyntheticActor, item_id: int, params: dict[str, object]
) -> BulkOutcomeResult:
    try:
        return await _with_panel_retry(partial(handle, actor, item_id, params))
    except RemnawavePanelUnavailableError:
        raise
    except AppError as error:
        return classify_bulk_error(error)
    except Exception:
        logger.exception(f"Bulk item '{item_id}' failed")
        return BulkOutcomeResult(outcome=BulkOutcome.FAILED, code=ErrorCode.INTERNAL_ERROR)


def _panel_down(error: RemnawavePanelUnavailableError) -> BulkOutcomeResult:
    return BulkOutcomeResult(outcome=BulkOutcome.FAILED, code=error.code)


def _queue_results(pipe: Pipeline, job_id: str, results: dict[int, BulkOutcomeResult]) -> None:
    counts = dict.fromkeys(BulkOutcome, 0)
    for item_id, result in results.items():
        counts[result.outcome] += 1
        if result.outcome is not BulkOutcome.DONE:
            failure = BulkJobFailureDto(id=item_id, code=result.code or ErrorCode.INTERNAL_ERROR)
            pipe.rpush(_failures_key(job_id), failure.model_dump_json())
    pipe.ltrim(_failures_key(job_id), 0, _FAILURES_KEPT - 1)
    pipe.expire(_failures_key(job_id), TTL_7D)
    for outcome, count in counts.items():
        pipe.hincrby(_job_key(job_id), outcome.value.lower(), count)


async def _process(
    job_id: str,
    actor: SyntheticActor,
    fresh: list[int],
    params: dict[str, object],
    handle: ItemHandler,
    handle_batch: Optional[BatchHandler],
) -> dict[int, BulkOutcomeResult]:
    token = BULK_JOB_ID.set(job_id)
    try:
        results: dict[int, BulkOutcomeResult] = {}
        if handle_batch is not None and fresh:
            try:
                results = await _with_panel_retry(partial(handle_batch, actor, fresh, params))
            except RemnawavePanelUnavailableError as error:
                raise _PanelDownError(dict.fromkeys(fresh, _panel_down(error))) from error
            except Exception:
                logger.exception(f"Bulk job '{job_id}' batch failed, handling one by one")
        for item_id in fresh:
            if item_id in results:
                continue
            try:
                results[item_id] = await _handle_one(handle, actor, item_id, params)
            except RemnawavePanelUnavailableError as error:
                unfinished = dict.fromkeys(fresh, _panel_down(error))
                raise _PanelDownError(unfinished | results) from error
        return results
    finally:
        BULK_JOB_ID.reset(token)


async def run_bulk_lane(
    redis: Redis,
    *,
    job_id: str,
    lane: int,
    handle: ItemHandler,
    requeue: Callable[[], Awaitable[object]],
    handle_batch: Optional[BatchHandler] = None,
) -> Optional[BulkJobDto]:
    job_key = _job_key(job_id)
    meta = await redis.hgetall(job_key)  # type: ignore[misc]
    if not meta or meta["status"] in (BulkJobStatus.DONE, BulkJobStatus.FAILED):
        return None
    if not await redis.eval(_RENEW_SLOT, 1, _SLOT_KEY, job_id, TTL_1H):  # type: ignore[misc]
        logger.warning(f"Bulk job '{job_id}' lost its slot, lane {lane} stops")
        return await _fail_job(redis, meta["scope"], job_id)
    await _transition(redis, job_id, BulkJobStatus.RUNNING, "started_at", BulkJobStatus.QUEUED)

    cursor = int(meta.get(f"cursor:{lane}", 0))
    lane_key = _lane_key(job_id, lane)
    raw_chunk = await redis.lrange(lane_key, cursor, cursor + _LANE_CHUNK - 1)  # type: ignore[misc]
    chunk = [int(item_id) for item_id in raw_chunk]

    async with redis.pipeline(transaction=False) as pipe:
        for item_id in chunk:
            pipe.sadd(_taken_key(job_id), item_id)
        pipe.expire(_taken_key(job_id), TTL_7D)
        added = await pipe.execute()
    fresh = [item_id for item_id, new in zip(chunk, added, strict=False) if new]

    try:
        results = await _process(
            job_id,
            restore_actor(json.loads(meta["actor"])),
            fresh,
            json.loads(meta["params"]),
            handle,
            handle_batch,
        )
    except _PanelDownError as error:
        logger.warning(f"Bulk job '{job_id}' failed: Remnawave panel unavailable")
        async with redis.pipeline(transaction=True) as pipe:
            _queue_results(pipe, job_id, error.results)
            await pipe.execute()
        return await _fail_job(redis, meta["scope"], job_id)

    async with redis.pipeline(transaction=True) as pipe:
        _queue_results(pipe, job_id, results)
        pipe.eval(_ADVANCE_CURSOR, 1, job_key, f"cursor:{lane}", cursor + len(chunk))
        pipe.llen(lane_key)
        *_, new_cursor, lane_length = await pipe.execute()

    if new_cursor < lane_length:
        await requeue()
        return None

    finished = await redis.eval(  # type: ignore[misc]
        _FINISH_LANE,
        3,
        job_key,
        _lanes_done_key(job_id),
        _SLOT_KEY,
        lane,
        datetime_now().isoformat(),
        TTL_7D,
        job_id,
    )
    if not finished:
        return None
    await release_bulk_slot(redis, job_id)
    job = await read_bulk_job(redis, meta["scope"], job_id)
    logger.info(f"Bulk job '{job_id}' finished as {job.status.value}")
    return job

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from enum import auto
from functools import partial
from typing import Final, Optional, TypeVar

from loguru import logger
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.asyncio.lock import Lock
from redis.exceptions import LockError, RedisError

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
    RetryableTaskError,
    ValidationError,
)
from app.core.resilient_transport import RECOVERY_TIMEOUT_S
from app.core.security.permissions import Permission
from app.core.utils.time import datetime_now

BULK_JOB_ID: Final[ContextVar[Optional[str]]] = ContextVar("bulk_job_id", default=None)

LANES: Final[int] = 10
_LANE_CHUNK: Final[int] = 50
# every failed id is kept, it has to be checked by hand; a skipped one was left as it was
_SKIPPED_KEPT: Final[int] = 100
_TRIES: Final[int] = 3
# past the panel breaker's cooldown: a retry inside it is refused without a request
_PANEL_RETRY_DELAY_S: Final[float] = RECOVERY_TIMEOUT_S + 5.0
_QUEUE_RETRY_DELAY_S: Final[float] = 1.0
# a dead worker's message comes back after minutes, its lease is long gone by then
_LANE_LEASE_S: Final[float] = 60.0
_LANE_LEASE_RENEW_S: Final[float] = 20.0

_SLOT_KEY: Final[str] = f"{REDIS_KEY_PREFIX}bulk:slot"

# a failed job keeps its slot: its lanes may still be handling their chunks, and a new
# job takes the slot over once none of them holds a lease
_TAKE_SLOT: Final[str] = """
local holder = redis.call('GET', KEYS[1])
if holder then
  if holder ~= ARGV[3] or redis.call('HGET', KEYS[2], 'status') ~= 'FAILED' then return 0 end
  for i = 3, #KEYS do
    if redis.call('EXISTS', KEYS[i]) == 1 then return 0 end
  end
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
return 1
"""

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

# results and cursor move together and only from the cursor the chunk was read at: a
# chunk is counted once, whichever chain of the lane gets here first; the run that did
# gets the same answer when it asks again after a lost one
_RECORD_CHUNK: Final[str] = """
local recorded_by = ARGV[1] .. ':by'
if tonumber(redis.call('HGET', KEYS[1], ARGV[1]) or '0') ~= tonumber(ARGV[2]) then
  if redis.call('HGET', KEYS[1], recorded_by) == ARGV[9] then return 1 end
  return 0
end
redis.call('HSET', KEYS[1], ARGV[1], ARGV[3], recorded_by, ARGV[9])
redis.call('HINCRBY', KEYS[1], 'done', ARGV[4])
local skipped = redis.call('HINCRBY', KEYS[1], 'skipped', ARGV[5]) - ARGV[5]
redis.call('HINCRBY', KEYS[1], 'failed', ARGV[6])
-- the failed ids come first
local kept = 9 + ARGV[6] + math.max(0, ARGV[7] - skipped)
for i = 10, math.min(#ARGV, kept) do redis.call('RPUSH', KEYS[2], ARGV[i]) end
redis.call('EXPIRE', KEYS[2], ARGV[8])
return 1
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
# whether the initiator still holds these permissions, as of now
AuthorityCheck = Callable[[SyntheticActor, list[Permission]], Awaitable[bool]]


def _job_key(job_id: str) -> str:
    return f"{REDIS_KEY_PREFIX}bulk:job:{job_id}"


def _lane_key(job_id: str, lane: int) -> str:
    return f"{_job_key(job_id)}:lane:{lane}"


def _lease_key(job_id: str, lane: int) -> str:
    return f"{_lane_key(job_id, lane)}:lease"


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
    permissions: list[Permission],
    params: dict[str, object],
) -> BulkJobDto:
    job_id = uuid.uuid4().hex
    try:
        if not await _take_slot(redis, job_id):
            raise ConflictError("A bulk job is already running", code=ErrorCode.BULK_JOB_RUNNING)
        await _write_job(redis, job_id, scope, action, ids, actor, permissions, params)
        return await read_bulk_job(redis, scope, job_id)
    except Exception:
        # only its own slot goes, another job's stays
        with suppress(RedisError):
            await _release_slot(redis, job_id)
        raise


async def _take_slot(redis: Redis, job_id: str) -> bool:
    holder = await redis.get(_SLOT_KEY) or ""
    taken = await redis.eval(  # type: ignore[misc]
        _TAKE_SLOT,
        2 + LANES,
        _SLOT_KEY,
        _job_key(holder),
        *(_lease_key(holder, lane) for lane in range(LANES)),
        job_id,
        TTL_1H,
        holder,
    )
    return bool(taken)


async def _write_job(
    redis: Redis,
    job_id: str,
    scope: str,
    action: str,
    ids: list[int],
    actor: Actor,
    permissions: list[Permission],
    params: dict[str, object],
) -> None:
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
                "permissions": json.dumps(permissions),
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


async def _release_slot(redis: Redis, job_id: str) -> None:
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


async def read_bulk_job_for_client(redis: Redis, scope: str, job_id: str) -> BulkJobDto:
    """FAILED only once no lane works any more: until then an id missing from the failures
    may still be handled, and a client repeating it would get the action done twice."""
    job = await read_bulk_job(redis, scope, job_id)
    if job.status is not BulkJobStatus.FAILED:
        return job
    if await redis.exists(*(_lease_key(job_id, lane) for lane in range(LANES))):
        return job.model_copy(update={"status": BulkJobStatus.RUNNING, "finished_at": None})
    # a lane may have recorded its chunk since the first read
    return await read_bulk_job(redis, scope, job_id)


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


async def fail_bulk_job(redis: Redis, scope: str, job_id: str) -> Optional[BulkJobDto]:
    """The job, only to the caller that failed it: that one reports it."""
    failed = await _transition(
        redis,
        job_id,
        BulkJobStatus.FAILED,
        "finished_at",
        BulkJobStatus.QUEUED,
        BulkJobStatus.RUNNING,
    )
    return await read_bulk_job(redis, scope, job_id) if failed else None


async def _retried(
    call: Callable[[], Awaitable[T]], error_type: type[Exception], delay_s: float
) -> T:
    for _ in range(_TRIES - 1):
        try:
            return await call()
        except error_type as error:
            logger.warning(f"Bulk job step failed, trying again in {delay_s:g}s: {error!r}")
        await asyncio.sleep(delay_s)
    return await call()


async def _with_panel_retry(call: Callable[[], Awaitable[T]]) -> T:
    return await _retried(call, RemnawavePanelUnavailableError, _PANEL_RETRY_DELAY_S)


async def queue_bulk_lanes(
    redis: Redis,
    *,
    scope: str,
    job_id: str,
    kick: Callable[..., Awaitable[object]],
    report: Callable[[BulkJobDto], Awaitable[None]],
) -> None:
    """Raises only when no lane got queued: queued ones may have done their work, which a
    caller that takes the job for not started would repeat."""
    lane = 0
    try:
        for lane in range(LANES):
            await _retried(partial(kick, job_id=job_id, lane=lane), Exception, _QUEUE_RETRY_DELAY_S)
    except Exception:
        # ids of a lane that isn't queued would never be handled; the queued ones stop
        # by the job's status
        try:
            failed = await _retried(
                partial(fail_bulk_job, redis, scope, job_id), RedisError, _QUEUE_RETRY_DELAY_S
            )
            if failed is not None:
                await report(failed)
        except Exception:
            logger.exception(f"Bulk job '{job_id}' failed to start and wasn't reported")
        if lane == 0:
            raise
        logger.exception(f"Bulk job '{job_id}' failed: lane {lane} can't be queued")


async def _renew_lease(redis: Redis, job_id: str, lock: Lock) -> None:
    while True:
        await asyncio.sleep(_LANE_LEASE_RENEW_S)
        try:
            await lock.reacquire()
            # a chunk may outlast the slot it was started with
            await redis.eval(_RENEW_SLOT, 1, _SLOT_KEY, job_id, TTL_1H)  # type: ignore[misc]
        except LockError:
            logger.warning("Bulk lane lost its lease")
            return
        except RedisError:
            logger.exception("Failed to renew a bulk lane's lease")


@asynccontextmanager
async def _lane_lease(redis: Redis, job_id: str, lane: int) -> AsyncIterator[None]:
    """One chain of a lane at a time, a second one waits: an id taken but not recorded
    is then left by a crash, never still being handled."""
    lock = redis.lock(_lease_key(job_id, lane), timeout=_LANE_LEASE_S)
    await lock.acquire()
    renewal = asyncio.create_task(_renew_lease(redis, job_id, lock))
    try:
        yield
    finally:
        renewal.cancel()
        try:
            await lock.release()
        except RedisError:
            logger.warning(f"Lease of lane {lane} of bulk job '{job_id}' was not released")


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


async def _record_chunk(
    redis: Redis, job_id: str, lane: int, cursor: int, results: dict[int, BulkOutcomeResult]
) -> bool:
    counts = dict.fromkeys(BulkOutcome, 0)
    failed: list[str] = []
    skipped: list[str] = []
    for item_id, result in results.items():
        counts[result.outcome] += 1
        if result.outcome is not BulkOutcome.DONE:
            failure = BulkJobFailureDto(id=item_id, code=result.code or ErrorCode.INTERNAL_ERROR)
            (failed if result.outcome is BulkOutcome.FAILED else skipped).append(
                failure.model_dump_json()
            )
    record = partial(
        redis.eval,
        _RECORD_CHUNK,
        2,
        _job_key(job_id),
        _failures_key(job_id),
        f"cursor:{lane}",
        cursor,
        cursor + len(results),
        counts[BulkOutcome.DONE],
        counts[BulkOutcome.SKIPPED],
        counts[BulkOutcome.FAILED],
        _SKIPPED_KEPT,
        TTL_7D,
        uuid.uuid4().hex,
        *failed,
        *skipped,
    )
    recorded = await _retried(record, RedisError, _QUEUE_RETRY_DELAY_S)  # type: ignore[arg-type]
    return bool(recorded)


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


async def _still_authorized(
    holds_authority: AuthorityCheck, actor: SyntheticActor, permissions: list[Permission]
) -> bool:
    try:
        return await holds_authority(actor, permissions)
    except Exception as error:
        # an unanswered check is no refusal, and no id of the chunk is taken yet
        raise RetryableTaskError(f"Couldn't check the initiator {actor.log}") from error


async def run_bulk_lane(
    redis: Redis,
    *,
    job_id: str,
    lane: int,
    holds_authority: AuthorityCheck,
    handle: ItemHandler,
    requeue: Callable[[], Awaitable[object]],
    handle_batch: Optional[BatchHandler] = None,
) -> Optional[BulkJobDto]:
    """Handles the lane's next chunk; the job comes back to the one lane that ended it."""
    async with _lane_lease(redis, job_id, lane):
        return await _run_chunk(
            redis,
            job_id=job_id,
            lane=lane,
            holds_authority=holds_authority,
            handle=handle,
            requeue=requeue,
            handle_batch=handle_batch,
        )


async def _run_chunk(
    redis: Redis,
    *,
    job_id: str,
    lane: int,
    holds_authority: AuthorityCheck,
    handle: ItemHandler,
    requeue: Callable[[], Awaitable[object]],
    handle_batch: Optional[BatchHandler],
) -> Optional[BulkJobDto]:
    job_key = _job_key(job_id)
    meta = await redis.hgetall(job_key)  # type: ignore[misc]
    if not meta or meta["status"] in (BulkJobStatus.DONE, BulkJobStatus.FAILED):
        return None
    if not await redis.eval(_RENEW_SLOT, 1, _SLOT_KEY, job_id, TTL_1H):  # type: ignore[misc]
        logger.warning(f"Bulk job '{job_id}' lost its slot, lane {lane} stops")
        return await fail_bulk_job(redis, meta["scope"], job_id)
    actor = restore_actor(json.loads(meta["actor"]))
    permissions = [Permission(value) for value in json.loads(meta["permissions"])]
    if not await _still_authorized(holds_authority, actor, permissions):
        logger.warning(f"{actor.log} no longer may run bulk job '{job_id}', lane {lane} stops")
        return await fail_bulk_job(redis, meta["scope"], job_id)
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
    # taken by a run that died before recording them: handling one again could extend it
    # twice
    lost = dict.fromkeys(
        (item_id for item_id in chunk if item_id not in fresh),
        BulkOutcomeResult(outcome=BulkOutcome.FAILED, code=ErrorCode.INTERNAL_ERROR),
    )

    try:
        results = await _process(
            job_id,
            actor,
            fresh,
            json.loads(meta["params"]),
            handle,
            handle_batch,
        )
    except _PanelDownError as error:
        logger.warning(f"Bulk job '{job_id}' failed: Remnawave panel unavailable")
        await _record_chunk(redis, job_id, lane, cursor, lost | error.results)
        return await fail_bulk_job(redis, meta["scope"], job_id)

    if not await _record_chunk(redis, job_id, lane, cursor, lost | results):
        logger.warning(f"Bulk job '{job_id}' lane {lane}: another run recorded this chunk")
        return None

    if cursor + len(chunk) < await redis.llen(lane_key):  # type: ignore[misc]
        try:
            await _retried(requeue, Exception, _QUEUE_RETRY_DELAY_S)
        except Exception:
            logger.exception(f"Bulk job '{job_id}' failed: lane {lane} can't be queued")
            return await fail_bulk_job(redis, meta["scope"], job_id)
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
    await _release_slot(redis, job_id)
    job = await read_bulk_job(redis, meta["scope"], job_id)
    logger.info(f"Bulk job '{job_id}' finished as {job.status.value}")
    return job

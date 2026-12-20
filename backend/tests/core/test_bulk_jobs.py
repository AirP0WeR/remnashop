import asyncio
from collections import Counter
from typing import Any, Final, Optional

import pytest
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core import bulk_jobs
from app.core.actor import SyntheticActor, restore_actor, snapshot_actor
from app.core.bulk_jobs import (
    BULK_JOB_ID,
    LANES,
    BatchHandler,
    BulkJobDto,
    BulkJobStatus,
    BulkOutcome,
    BulkOutcomeResult,
    ItemHandler,
    create_bulk_job,
    read_bulk_job,
    read_bulk_job_actor,
    read_bulk_job_for_client,
    run_bulk_lane,
)
from app.core.enums import Role
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    RemnawavePanelUnavailableError,
    RetryableTaskError,
)
from app.core.resilient_transport import RECOVERY_TIMEOUT_S
from app.core.security.permissions import Permission, PermissionPolicy

# read before the fixture below zeroes it
_PANEL_RETRY_DELAY_S: Final[float] = bulk_jobs._PANEL_RETRY_DELAY_S
_PERMISSIONS: Final[list[Permission]] = [
    Permission.SUBSCRIPTIONS_BULK_DELETE,
    Permission.SUBSCRIPTIONS_DELETE,
]
_SCOPE: Final[str] = "subscriptions"
_DONE: Final[BulkOutcomeResult] = BulkOutcomeResult(outcome=BulkOutcome.DONE)


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bulk_jobs, "_PANEL_RETRY_DELAY_S", 0.0)
    monkeypatch.setattr(bulk_jobs, "_QUEUE_RETRY_DELAY_S", 0.0)


class _WorkerDiedError(BaseException):
    pass


def _admin(revokes: Optional[list[str]] = None) -> SyntheticActor:
    return SyntheticActor(
        id=7,
        role=Role.ADMIN,
        name="Admin",
        is_privileged=True,
        log="[admin:7]",
        permission_revokes=revokes,
        login="admin",
    )


async def _create(redis: Redis, ids: list[int]) -> str:
    job = await create_bulk_job(
        redis,
        scope=_SCOPE,
        action="DELETE",
        ids=ids,
        actor=_admin(),
        permissions=_PERMISSIONS,
        params={"days": 3},
    )
    assert job.job_id is not None
    return job.job_id


async def _noop_requeue() -> None:
    return None


async def _authorized(actor: SyntheticActor, permissions: list[Permission]) -> bool:
    return True


async def _run(redis: Redis, job_id: str, lane: int, handle: ItemHandler) -> Optional[BulkJobDto]:
    return await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=lane,
        holds_authority=_authorized,
        handle=handle,
        requeue=_noop_requeue,
    )


async def _drain(
    redis: Redis,
    job_id: str,
    handle: ItemHandler,
    handle_batch: Optional[BatchHandler] = None,
) -> list[BulkJobDto]:
    finished: list[BulkJobDto] = []
    pending: list[bool] = []

    async def requeue() -> None:
        pending.append(True)

    for lane in range(LANES):
        pending.append(True)
        while pending:
            pending.pop()
            result = await run_bulk_lane(
                redis,
                job_id=job_id,
                lane=lane,
                holds_authority=_authorized,
                handle=handle,
                requeue=requeue,
                handle_batch=handle_batch,
            )
            if result is not None:
                finished.append(result)
    return finished


def test_snapshot_round_trip_keeps_identity_and_effective_permissions() -> None:
    restored = restore_actor(snapshot_actor(_admin(revokes=["USERS_VIEW"])))

    assert restored.role == Role.ADMIN
    assert restored.id == 7
    assert restored.login == "admin"
    assert PermissionPolicy.has_permission(restored, Permission.USERS_VIEW) is False
    assert PermissionPolicy.has_permission(restored, Permission.SUBSCRIPTIONS_VIEW) is True
    assert restored.is_system is False


def test_a_panel_retry_comes_after_the_breaker_lets_requests_through() -> None:
    assert _PANEL_RETRY_DELAY_S > RECOVERY_TIMEOUT_S


async def test_a_job_that_failed_to_be_written_frees_the_slot(
    redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*args: object, **kwargs: object) -> None:
        raise RedisConnectionError("down")

    with monkeypatch.context() as patch:
        patch.setattr(Pipeline, "execute", down)
        with pytest.raises(RedisConnectionError):
            await _create(redis, [1])

    await _create(redis, [1])  # slot is free


@pytest.mark.parametrize(("broken_kicks", "status"), [(2, "RUNNING"), (3, "FAILED")])
async def test_a_requeue_is_retried_and_then_fails_the_job(
    redis: Redis, broken_kicks: int, status: str
) -> None:
    job_id = await _create(redis, list(range(1000)))  # 100 ids a lane, two chunks
    kicks = 0

    async def flaky_requeue() -> None:
        nonlocal kicks
        kicks += 1
        if kicks <= broken_kicks:
            raise ConnectionError("broker down")

    async def done(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        return _DONE

    result = await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=0,
        holds_authority=_authorized,
        handle=done,
        requeue=flaky_requeue,
    )

    job = await read_bulk_job(redis, _SCOPE, job_id)
    assert (job.status, job.done) == (status, 50)
    assert (result is not None) is (status == "FAILED")
    if result is not None:
        # the other lanes stop and don't report it again
        assert await _drain(redis, job_id, done) == []
        await _create(redis, [1])  # slot is free


async def test_second_job_is_refused_while_one_runs(redis: Redis) -> None:
    await _create(redis, [1, 2])

    with pytest.raises(ConflictError) as error:
        await _create(redis, [3])

    assert error.value.code == ErrorCode.BULK_JOB_RUNNING


async def test_lanes_process_every_id_once_and_finish(redis: Redis) -> None:
    ids = list(range(1, 124))
    job_id = await _create(redis, ids)
    seen: Counter[int] = Counter()

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        assert params == {"days": 3}
        assert actor.id == 7
        seen[item_id] += 1
        return _DONE

    finished = await _drain(redis, job_id, handle)

    assert seen == Counter(ids)
    assert len(finished) == 1
    assert finished[0].status == BulkJobStatus.DONE
    assert finished[0].done == 123
    assert finished[0].finished_at is not None
    await _create(redis, [1])  # slot is free


async def test_redelivered_chunk_skips_taken_ids(redis: Redis) -> None:
    job_id = await _create(redis, list(range(40)))  # lane 1: 1, 11, 21, 31
    calls: list[int] = []

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        calls.append(item_id)
        if item_id == 21 and calls.count(21) == 1:
            raise _WorkerDiedError
        return _DONE

    with pytest.raises(_WorkerDiedError):
        await run_bulk_lane(
            redis,
            job_id=job_id,
            lane=1,
            holds_authority=_authorized,
            handle=handle,
            requeue=_noop_requeue,
        )
    finished = await _drain(redis, job_id, handle)

    # the whole chunk was marked taken before the crash: reported, not handled again
    assert [item_id for item_id in calls if item_id % 10 == 1] == [1, 11, 21]
    assert len(finished) == 1
    job = finished[0]
    assert (job.status, job.done, job.failed) == (BulkJobStatus.DONE, 36, 4)
    assert [(f.id, f.code) for f in job.failures] == [
        (item_id, ErrorCode.INTERNAL_ERROR) for item_id in (1, 11, 21, 31)
    ]


async def test_an_unexpected_error_fails_the_item_and_the_lane_goes_on(redis: Redis) -> None:
    job_id = await _create(redis, [1, 2, 3])

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        if item_id == 2:
            raise RuntimeError("bug")
        return _DONE

    finished = await _drain(redis, job_id, handle)

    assert len(finished) == 1
    job = finished[0]
    assert job.status == BulkJobStatus.DONE
    assert (job.done, job.skipped, job.failed) == (2, 0, 1)
    assert [(f.id, f.code) for f in job.failures] == [(2, "INTERNAL_ERROR")]


async def test_two_chains_of_one_lane_count_every_id_once(
    redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk_jobs, "_LANE_LEASE_S", 0.3)
    monkeypatch.setattr(bulk_jobs, "_LANE_LEASE_RENEW_S", 0.1)
    ids = list(range(1100))  # lane 0: 110 ids, three chunks
    job_id = await _create(redis, ids)
    seen: Counter[int] = Counter()
    copies: list[asyncio.Task[Optional[BulkJobDto]]] = []

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        if not copies:
            # a redelivered copy of this lane arrives mid-chunk, which outlasts the lease
            copies.append(asyncio.create_task(_run(redis, job_id, 0, handle)))
            await asyncio.sleep(0.6)
        seen[item_id] += 1
        return _DONE

    finished = await _drain(redis, job_id, handle)

    await asyncio.gather(*copies)
    assert seen == Counter(ids)
    assert (finished[0].done, finished[0].failed) == (1100, 0)


async def test_a_chain_that_lost_its_lease_records_nothing_over_the_other(redis: Redis) -> None:
    job_id = await _create(redis, list(range(20)))  # lane 1: 1, 11
    stolen = False

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        nonlocal stolen
        if not stolen:
            stolen = True
            # the process hung past its lease and a copy took the chunk for a crashed one
            await redis.delete(f"{bulk_jobs._lane_key(job_id, 1)}:lease")
            await _run(redis, job_id, 1, handle)
        return _DONE

    await _run(redis, job_id, 1, handle)

    job = await read_bulk_job(redis, _SCOPE, job_id)
    assert job.done + job.skipped + job.failed == 2


async def test_batch_handles_the_chunk_in_one_call(redis: Redis) -> None:
    job_id = await _create(redis, list(range(1, 31)))
    batches: list[list[int]] = []

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        raise AssertionError("one-by-one path used")

    async def handle_batch(
        actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        batches.append(ids)
        return dict.fromkeys(ids, _DONE)

    finished = await _drain(redis, job_id, handle, handle_batch)

    assert len(batches) == LANES
    assert finished[0].done == 30


async def test_a_failing_batch_falls_back_to_one_by_one(redis: Redis) -> None:
    job_id = await _create(redis, list(range(30)))  # lane 2: 2, 12, 22
    calls: list[int] = []

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        calls.append(item_id)
        return _DONE

    async def handle_batch(
        actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        raise RuntimeError("rolled back")

    await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=2,
        holds_authority=_authorized,
        handle=handle,
        requeue=_noop_requeue,
        handle_batch=handle_batch,
    )

    assert calls == [2, 12, 22]
    assert (await read_bulk_job(redis, _SCOPE, job_id)).done == 3


async def test_panel_down_fails_the_job_and_stops_other_lanes(redis: Redis) -> None:
    job_id = await _create(redis, [0, 1, 2])
    attempts: list[int] = []

    async def failing(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        attempts.append(item_id)
        raise RemnawavePanelUnavailableError("down")

    async def unreachable(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        raise AssertionError("lane ran after the job failed")

    result = await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=1,
        holds_authority=_authorized,
        handle=failing,
        requeue=_noop_requeue,
    )
    await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=2,
        holds_authority=_authorized,
        handle=unreachable,
        requeue=_noop_requeue,
    )

    assert result is not None
    assert (result.status, result.failed) == (BulkJobStatus.FAILED, 1)
    assert attempts == [1, 1, 1]
    job = await read_bulk_job(redis, _SCOPE, job_id)
    assert job.status == BulkJobStatus.FAILED
    assert job.finished_at is not None
    assert [(f.id, f.code) for f in job.failures] == [(1, ErrorCode.REMNAWAVE_UNAVAILABLE)]
    await _create(redis, [1])  # slot is free


async def test_panel_down_mid_chunk_counts_the_done_and_fails_the_rest(redis: Redis) -> None:
    job_id = await _create(redis, list(range(40)))  # lane 5: 5, 15, 25, 35

    async def down_from_25(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        if item_id >= 25:
            raise RemnawavePanelUnavailableError("down")
        return _DONE

    async def down_batch(
        actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        raise RuntimeError("batch broke")

    result = await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=5,
        holds_authority=_authorized,
        handle=down_from_25,
        handle_batch=down_batch,
        requeue=_noop_requeue,
    )

    assert result is not None
    assert (result.status, result.done, result.failed) == (BulkJobStatus.FAILED, 2, 2)
    assert [(f.id, f.code) for f in result.failures] == [
        (25, ErrorCode.REMNAWAVE_UNAVAILABLE),
        (35, ErrorCode.REMNAWAVE_UNAVAILABLE),
    ]


async def test_a_running_job_without_the_slot_reads_as_failed(redis: Redis) -> None:
    job_id = await _create(redis, [1, 2])
    # the lane chain got lost and the slot expired
    await redis.delete(bulk_jobs._SLOT_KEY)

    assert (await read_bulk_job(redis, _SCOPE, job_id)).status is BulkJobStatus.FAILED


async def test_lanes_of_a_job_that_lost_its_slot_handle_nothing(redis: Redis) -> None:
    job_id = await _create(redis, list(range(30)))
    # the worker was down past the slot's TTL
    await redis.delete(bulk_jobs._SLOT_KEY)

    async def unreachable(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        raise AssertionError("a lane ran without the slot")

    finished = await _drain(redis, job_id, unreachable)

    assert [(job.status, job.done, job.failed) for job in finished] == [
        (BulkJobStatus.FAILED, 0, 0)
    ]
    assert finished[0].finished_at is not None
    assert await redis.hget(bulk_jobs._job_key(job_id), "status") == "FAILED"  # type: ignore[misc]
    assert await redis.get(bulk_jobs._SLOT_KEY) is None


@pytest.mark.parametrize("started", [False, True])
async def test_old_lanes_leave_the_slot_of_a_new_job_alone(redis: Redis, started: bool) -> None:
    old_id = await _create(redis, list(range(30)))

    async def done(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        return _DONE

    async def unreachable(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        raise AssertionError("an old lane ran beside the new job")

    if started:
        await run_bulk_lane(
            redis,
            job_id=old_id,
            lane=0,
            holds_authority=_authorized,
            handle=done,
            requeue=_noop_requeue,
        )
    await redis.delete(bulk_jobs._SLOT_KEY)
    new_id = await _create(redis, [1])
    await redis.expire(bulk_jobs._SLOT_KEY, 100)

    finished = await _drain(redis, old_id, unreachable)

    assert [job.status for job in finished] == [BulkJobStatus.FAILED]
    assert await redis.get(bulk_jobs._SLOT_KEY) == new_id
    assert 0 < await redis.ttl(bulk_jobs._SLOT_KEY) <= 100
    assert [job.status for job in await _drain(redis, new_id, done)] == [BulkJobStatus.DONE]


async def test_a_slot_lost_during_the_last_chunk_fails_the_job(redis: Redis) -> None:
    old_id = await _create(redis, [1])
    new_ids: list[str] = []

    async def losing_the_slot(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        await redis.delete(bulk_jobs._SLOT_KEY)
        new_ids.append(await _create(redis, [2]))
        await redis.expire(bulk_jobs._SLOT_KEY, 100)
        return _DONE

    for lane in range(1, LANES):
        await run_bulk_lane(
            redis,
            job_id=old_id,
            lane=lane,
            holds_authority=_authorized,
            handle=losing_the_slot,
            requeue=_noop_requeue,
        )
    result = await run_bulk_lane(
        redis,
        job_id=old_id,
        lane=0,
        holds_authority=_authorized,
        handle=losing_the_slot,
        requeue=_noop_requeue,
    )

    assert result is not None
    assert (result.status, result.done) == (BulkJobStatus.FAILED, 1)
    assert await redis.get(bulk_jobs._SLOT_KEY) == new_ids[0]
    assert 0 < await redis.ttl(bulk_jobs._SLOT_KEY) <= 100


async def test_a_job_with_no_ids_finishes_and_frees_the_slot(redis: Redis) -> None:
    job_id = await _create(redis, [])

    async def unreachable(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        raise AssertionError("no id to handle")

    finished = await _drain(redis, job_id, unreachable)

    assert [(job.status, job.total) for job in finished] == [(BulkJobStatus.DONE, 0)]
    await _create(redis, [1])  # slot is free


async def test_failures_keep_ids_and_codes(redis: Redis) -> None:
    job_id = await _create(redis, list(range(20)))  # lane 3: 3, 13

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        if item_id == 13:
            raise NotFoundError("gone", code=ErrorCode.USER_NOT_FOUND)
        return _DONE

    await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=3,
        holds_authority=_authorized,
        handle=handle,
        requeue=_noop_requeue,
    )

    job = await read_bulk_job(redis, _SCOPE, job_id)
    assert (job.done, job.skipped, job.failed) == (1, 1, 0)
    assert [(f.id, f.code) for f in job.failures] == [(13, "USER_NOT_FOUND")]


async def test_every_failed_id_is_kept_and_only_the_first_skipped_ones(redis: Redis) -> None:
    ids = list(range(1000))
    job_id = await _create(redis, ids)

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        if item_id % 2:
            return BulkOutcomeResult(outcome=BulkOutcome.FAILED, code=ErrorCode.INTERNAL_ERROR)
        raise NotFoundError("gone", code=ErrorCode.USER_NOT_FOUND)

    await _drain(redis, job_id, handle)

    job = await read_bulk_job(redis, _SCOPE, job_id)
    assert (job.skipped, job.failed) == (500, 500)
    by_code = Counter(f.code for f in job.failures)
    assert by_code == {ErrorCode.INTERNAL_ERROR: 500, ErrorCode.USER_NOT_FOUND: 100}
    assert {f.id for f in job.failures if f.code is ErrorCode.INTERNAL_ERROR} == set(ids[1::2])


async def test_job_actor_is_the_initiator(redis: Redis) -> None:
    job_id = await _create(redis, [1])

    actor = await read_bulk_job_actor(redis, job_id)

    assert (actor.id, actor.role) == (7, Role.ADMIN)
    with pytest.raises(NotFoundError):
        await read_bulk_job_actor(redis, "missing")


async def test_read_with_wrong_scope_is_not_found(redis: Redis) -> None:
    job_id = await _create(redis, [1])

    with pytest.raises(NotFoundError) as error:
        await read_bulk_job(redis, "users", job_id)

    assert error.value.code == ErrorCode.BULK_JOB_NOT_FOUND


async def test_handlers_run_inside_the_job_id_context(redis: Redis) -> None:
    job_id = await _create(redis, list(range(10)))  # lane 4: 4
    seen: list[Optional[str]] = []

    async def handle(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        seen.append(BULK_JOB_ID.get())
        return _DONE

    await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=4,
        holds_authority=_authorized,
        handle=handle,
        requeue=_noop_requeue,
    )

    assert seen == [job_id]
    assert BULK_JOB_ID.get() is None


async def test_a_refused_initiator_fails_the_job_before_a_chunk_is_taken(redis: Redis) -> None:
    job_id = await _create(redis, list(range(30)))
    asked: list[tuple[int, list[Permission]]] = []

    async def refused(actor: SyntheticActor, permissions: list[Permission]) -> bool:
        asked.append((actor.id, permissions))
        return False

    async def unreachable(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        raise AssertionError("a chunk was taken")

    results = [
        await run_bulk_lane(
            redis,
            job_id=job_id,
            lane=lane,
            holds_authority=refused,
            handle=unreachable,
            requeue=_noop_requeue,
        )
        for lane in range(LANES)
    ]

    reported = [job for job in results if job is not None]
    assert [(job.status, job.done, job.failed) for job in reported] == [
        (BulkJobStatus.FAILED, 0, 0)
    ]
    assert asked == [(7, _PERMISSIONS)]
    assert not await redis.exists(bulk_jobs._taken_key(job_id))
    await _create(redis, [1])  # slot is free


async def test_an_authority_check_without_an_answer_is_retried_not_refused(redis: Redis) -> None:
    job_id = await _create(redis, [1])

    async def database_down(actor: SyntheticActor, permissions: list[Permission]) -> bool:
        raise ConnectionError("database down")

    async def done(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        return _DONE

    with pytest.raises(RetryableTaskError):
        await run_bulk_lane(
            redis,
            job_id=job_id,
            lane=0,
            holds_authority=database_down,
            handle=done,
            requeue=_noop_requeue,
        )

    assert (await read_bulk_job(redis, _SCOPE, job_id)).status is BulkJobStatus.QUEUED
    finished = await _drain(redis, job_id, done)
    assert [(job.status, job.done) for job in finished] == [(BulkJobStatus.DONE, 1)]


@pytest.mark.parametrize("failure", ["panel", "authority", "requeue"])
async def test_no_job_starts_while_a_lane_of_the_failed_one_works(
    redis: Redis, failure: str
) -> None:
    job_id = await _create(redis, list(range(1000)))  # 100 ids a lane, two chunks
    working, go_on = asyncio.Event(), asyncio.Event()

    async def slow(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        working.set()
        await go_on.wait()
        return _DONE

    async def item(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        if failure == "panel":
            raise RemnawavePanelUnavailableError("down")
        return _DONE

    async def authority(actor: SyntheticActor, permissions: list[Permission]) -> bool:
        return failure != "authority"

    async def broker_down() -> None:
        raise ConnectionError("broker down")

    busy = asyncio.create_task(_run(redis, job_id, 0, slow))
    await working.wait()
    failed = await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=1,
        holds_authority=authority,
        handle=item,
        requeue=broker_down,
    )

    assert failed is not None
    assert failed.status is BulkJobStatus.FAILED
    with pytest.raises(ConflictError) as error:
        await _create(redis, [1])
    assert error.value.code == ErrorCode.BULK_JOB_RUNNING
    # its counters still change: a client repeating the job now would repeat lane 0's ids
    seen = await read_bulk_job_for_client(redis, _SCOPE, job_id)
    assert (seen.status, seen.finished_at) == (BulkJobStatus.RUNNING, None)

    go_on.set()
    await busy
    seen = await read_bulk_job_for_client(redis, _SCOPE, job_id)
    assert seen.status is BulkJobStatus.FAILED
    assert seen.finished_at is not None
    assert seen.done >= 50
    await _create(redis, [1])  # slot is free


async def test_a_client_gets_the_counters_of_a_lane_that_ended_between_the_reads(
    redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = await _create(redis, [0, 1])
    await bulk_jobs.fail_bulk_job(redis, _SCOPE, job_id)
    exists = redis.exists

    async def ended_before_the_check(*keys: str) -> int:
        await redis.hincrby(bulk_jobs._job_key(job_id), "done", 1)  # type: ignore[misc]
        return int(await exists(*keys))

    monkeypatch.setattr(redis, "exists", ended_before_the_check)
    seen = await read_bulk_job_for_client(redis, _SCOPE, job_id)

    assert (seen.status, seen.done) == (BulkJobStatus.FAILED, 1)


async def test_a_dead_worker_holds_a_failed_jobs_slot_only_for_its_lease(
    redis: Redis,
) -> None:
    job_id = await _create(redis, [1])
    await redis.set(f"{bulk_jobs._lane_key(job_id, 3)}:lease", "dead", px=200)
    await bulk_jobs.fail_bulk_job(redis, _SCOPE, job_id)

    with pytest.raises(ConflictError):
        await _create(redis, [1])
    await asyncio.sleep(0.3)
    await _create(redis, [1])


async def test_a_long_chunk_keeps_the_slot(redis: Redis, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bulk_jobs, "_LANE_LEASE_RENEW_S", 0.05)
    job_id = await _create(redis, [1])

    async def outlasting(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        await redis.pexpire(bulk_jobs._SLOT_KEY, 200)
        await asyncio.sleep(0.4)
        return _DONE

    await _run(redis, job_id, 0, outlasting)

    assert await redis.get(bulk_jobs._SLOT_KEY) == job_id


async def test_a_chunk_whose_record_lost_its_answer_is_counted_once_and_goes_on(
    redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = await _create(redis, list(range(1000)))
    real_eval = redis.eval
    lost: list[bool] = []
    requeued: list[bool] = []

    async def answer_lost_once(script: str, *args: Any) -> Any:
        answer = await real_eval(script, *args)  # type: ignore[misc]
        if script == bulk_jobs._RECORD_CHUNK and not lost:
            lost.append(True)
            raise RedisConnectionError("answer lost")
        return answer

    async def done(
        actor: SyntheticActor, item_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        return _DONE

    async def requeue() -> None:
        requeued.append(True)

    monkeypatch.setattr(redis, "eval", answer_lost_once)
    await run_bulk_lane(
        redis,
        job_id=job_id,
        lane=0,
        holds_authority=_authorized,
        handle=done,
        requeue=requeue,
    )

    assert lost
    assert (await read_bulk_job(redis, _SCOPE, job_id)).done == 50
    assert requeued == [True]

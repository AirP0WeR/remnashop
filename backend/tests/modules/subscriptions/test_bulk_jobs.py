from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Final, Optional

import httpx
import pytest
from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from remnapy import RemnawaveSDK
from remnapy.enums import TrafficLimitStrategy
from remnapy.models import UpdateUserRequestDto
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import bulk_jobs
from app.core.bulk_jobs import BulkJobDto, BulkJobStatus
from app.core.constants import MB_TO_BYTES
from app.core.db.models import EventOutboxEntry, User
from app.core.db.uow import UnitOfWork
from app.core.enums import Role, SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    PermissionDeniedError,
    RemnawavePanelUnavailableError,
    ValidationError,
)
from app.core.outbox_event_publisher import OutboxEventPublisher
from app.core.utils.time import datetime_now, truncate_to_ms
from app.modules.api_tokens import ApiTokenRepository
from app.modules.settings import SettingsRepository
from app.modules.settings.dto import UpdateGraceSettingsDto
from app.modules.subscriptions.credit_segment_repository import CreditSegmentRepository
from app.modules.subscriptions.dto import (
    HoldReason,
    RunSubscriptionBulkLaneDto,
    StartSubscriptionBulkJobDto,
    SubscriptionBulkFilterDto,
    SubscriptionDto,
    UpdateSubscriptionDto,
)
from app.modules.subscriptions.events import SwitchOffSource
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.revoker import PanelSubscriptionRevoker
from app.modules.subscriptions.unlimited import expiry_after
from app.modules.subscriptions.usecases import (
    DeleteSubscriptionUseCase,
    DisableExpiredSubscriptionUseCase,
    ExtendSubscriptionUseCase,
    RunSubscriptionBulkLaneUseCase,
    StartSubscriptionBulkDeleteUseCase,
    StartSubscriptionBulkExtendUseCase,
)
from app.modules.users import BulkAuthority
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository
from tests.fakes.dispatch import RecordingDispatch
from tests.fakes.remnawave import FakeUserStore, _user_payload, make_fake_remnawave_transport
from tests.modules.subscriptions.factories import create_subscription, make_switch_offs

_BULK_DELETE: Final[str] = "POST /api/users/bulk/delete"
_BULK_EXTEND: Final[str] = "POST /api/users/bulk/extend-expiration-date"
_IP: Final[str] = "10.0.0.8"


def _failing_once(real: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    failed: list[bool] = []

    async def call(*args: Any, **kwargs: Any) -> Any:
        if not failed:
            failed.append(True)
            raise RuntimeError("database hiccup")
        return await real(*args, **kwargs)

    return call


class _Env:
    def __init__(
        self,
        session: AsyncSession,
        redis: Redis,
        remnawave_sdk: RemnawaveSDK,
        store: FakeUserStore,
        calls: Counter[str],
    ) -> None:
        self.session = session
        self.redis = redis
        self.sdk = remnawave_sdk
        self.store = store
        self.calls = calls
        self.subscriptions = SubscriptionRepository(session)
        self.users = UserRepository(session)
        self.uow = UnitOfWork(session)
        self.events = OutboxEventPublisher(self.uow, RecordingDispatch())
        self.lanes = RecordingDispatch()
        lifecycle = self.lifecycle = SubscriptionLifecycleService(
            self.subscriptions, CreditSegmentRepository(session)
        )
        revoker = PanelSubscriptionRevoker(self.subscriptions, remnawave_sdk)
        self.single_extend = ExtendSubscriptionUseCase(
            self.subscriptions,
            self.users,
            remnawave_sdk,
            self.events,
            self.uow,
            lifecycle,
            SettingsRepository(session),
        )
        self.lane = RunSubscriptionBulkLaneUseCase(
            redis,
            self.subscriptions,
            self.users,
            revoker,
            remnawave_sdk,
            lifecycle,
            self.events,
            self.uow,
            DeleteSubscriptionUseCase(
                self.subscriptions, self.users, revoker, self.events, self.uow
            ),
            self.single_extend,
            BulkAuthority(self.users, ApiTokenRepository(session), self.uow),
            self.lanes,
        )
        start_args = (redis, self.subscriptions, self.uow, self.events, self.lanes)
        self.delete = StartSubscriptionBulkDeleteUseCase(*start_args)
        self.extend = StartSubscriptionBulkExtendUseCase(*start_args)

    async def drain(self) -> None:
        while self.lanes.messages:
            await self.lane.system(RunSubscriptionBulkLaneDto(**self.lanes.messages.pop(0)))

    async def job(self, job_id: Optional[str]) -> BulkJobDto:
        assert job_id is not None
        return await bulk_jobs.read_bulk_job(self.redis, "subscriptions", job_id)

    async def subscription(
        self,
        panel_id: int,
        expire_at: datetime,
        status: SubscriptionStatus = SubscriptionStatus.ACTIVE,
        owner_role: Role = Role.USER,
    ) -> SubscriptionDto:
        expire_at = truncate_to_ms(expire_at)
        subscription = await create_subscription(
            self.subscriptions,
            self.users,
            telegram_id=panel_id,
            remnawave_user_id=panel_id,
            status=status,
            expire_at=expire_at,
        )
        if owner_role is not Role.USER:
            await self.session.execute(
                update(User).where(User.id == subscription.user_id).values(role=owner_role)
            )
        payload = _user_payload(user_id=panel_id, username=f"rs_{panel_id}", expire_at=expire_at)
        if status is SubscriptionStatus.EXPIRED:
            payload["status"] = "EXPIRED"
        self.store[panel_id] = payload
        await self.session.commit()
        return subscription

    async def actor(
        self,
        role: Role,
        grants: Optional[list[str]] = None,
        revokes: Optional[list[str]] = None,
    ) -> UserDto:
        user = await self.users.create(
            CreateUserDto(
                name=role.name,
                role=role,
                login=role.name.lower(),
                permission_grants=grants,
                permission_revokes=revokes,
            )
        )
        await self.session.commit()
        return user

    def panel_expire_at(self, panel_id: int) -> datetime:
        return truncate_to_ms(
            datetime.fromisoformat(str(self.store[panel_id]["expireAt"]).replace("Z", "+00:00"))
        )

    async def events_of(self, event_type: str) -> list[EventOutboxEntry]:
        return list(
            await self.session.scalars(
                select(EventOutboxEntry)
                .where(EventOutboxEntry.event_type == event_type)
                .order_by(EventOutboxEntry.id)
            )
        )


@pytest.fixture
def env(session: AsyncSession, redis: Redis) -> _Env:
    calls: Counter[str] = Counter()
    transport, store, _ = make_fake_remnawave_transport(calls=calls)
    sdk = RemnawaveSDK(
        client=httpx.AsyncClient(transport=transport, base_url="http://fake-panel.test/api")
    )
    return _Env(session, redis, sdk, store, calls)


def _lanes(monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    monkeypatch.setattr(bulk_jobs, "LANES", count)


@pytest.fixture(autouse=True)
def _one_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    # one lane: the chunk holds every id of the job
    _lanes(monkeypatch, 1)


def _future(days: int = 10) -> datetime:
    return datetime_now() + timedelta(days=days)


async def test_bulk_delete_removes_a_chunk_with_one_panel_call(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    targets = [await env.subscription(97_001 + i, _future()) for i in range(3)]

    started = await env.delete(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[t.id for t in targets])
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.status, job.total, job.done) == (BulkJobStatus.DONE, 3, 3)
    for target in targets:
        stored = await env.subscriptions.get_by_id(target.id)
        assert stored.status is SubscriptionStatus.DELETED
        assert target.remnawave_user_id not in env.store
    assert env.calls[_BULK_DELETE] == 1
    assert not [call for call in env.calls if call.startswith("DELETE ")]
    edits = await env.events_of("SubscriptionEditedEvent")
    assert [(e.payload["action"], e.actor_id, e.ip_address, e.bulk_job_id) for e in edits] == [
        ("delete", owner.id, _IP, started.job_id)
    ] * 3
    phases = await env.events_of("SubscriptionBulkJobEvent")
    assert [(e.payload["phase"], e.actor_id, e.bulk_job_id) for e in phases] == [
        ("started", owner.id, None),
        ("finished", owner.id, None),
    ]
    assert [e.payload["status"] for e in phases] == ["QUEUED", "DONE"]
    assert phases[1].payload["done"] == 3


async def test_bulk_delete_skips_a_hidden_staff_subscription(env: _Env) -> None:
    admin = await env.actor(
        Role.ADMIN, grants=["SUBSCRIPTIONS_BULK_DELETE", "SUBSCRIPTIONS_DELETE"]
    )
    staff = await env.subscription(97_011, _future(), owner_role=Role.ADMIN)
    customer = await env.subscription(97_012, _future())

    started = await env.delete(
        admin, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[staff.id, customer.id])
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.skipped) == (1, 1)
    assert [(f.id, f.code) for f in job.failures] == [
        (staff.id, ErrorCode.SUBSCRIPTION_NOT_FOUND.value)
    ]
    assert 97_011 in env.store
    assert (await env.subscriptions.get_by_id(staff.id)).status is SubscriptionStatus.ACTIVE


async def test_a_failing_delete_batch_leaves_no_deleted_row_with_a_live_panel_user(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.actor(Role.OWNER)
    targets = [await env.subscription(97_021 + i, _future()) for i in range(3)]
    real_mark_deleted = env.subscriptions.mark_deleted
    seen: list[int] = []

    async def failing_once(subscription_id: int) -> SubscriptionDto:
        seen.append(subscription_id)
        if len(seen) == 2:
            raise RuntimeError("database hiccup")
        return await real_mark_deleted(subscription_id)

    monkeypatch.setattr(env.subscriptions, "mark_deleted", failing_once)

    started = await env.delete(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[t.id for t in targets])
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.failed) == (3, 0)
    for target in targets:
        assert (await env.subscriptions.get_by_id(target.id)).status is SubscriptionStatus.DELETED
        assert target.remnawave_user_id not in env.store
    edits = await env.events_of("SubscriptionEditedEvent")
    assert len(edits) == 3


async def test_bulk_extend_adds_days_with_one_panel_call(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    active = [await env.subscription(97_031 + i, _future()) for i in range(2)]
    expired = await env.subscription(
        97_033, datetime_now() - timedelta(days=2), SubscriptionStatus.EXPIRED
    )
    targets = [*active, expired]

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[t.id for t in targets], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 3
    for target in targets:
        stored = await env.subscriptions.get_by_id(target.id)
        assert stored.expire_at == target.expire_at + timedelta(days=5)
        assert env.panel_expire_at(target.remnawave_user_id) == stored.expire_at
        assert stored.status is SubscriptionStatus.ACTIVE
    assert env.store[97_033]["status"] == "ACTIVE"
    assert env.calls[_BULK_EXTEND] == 1
    assert env.calls["PATCH /api/users"] == 0
    edits = await env.events_of("SubscriptionEditedEvent")
    assert [(e.payload["action"], e.payload["changed_fields"]) for e in edits] == [
        ("extend", ["expire_at"])
    ] * 3


async def test_a_failing_extend_batch_after_the_panel_adds_the_days_once(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.actor(Role.OWNER)
    targets = [await env.subscription(97_101 + i, _future()) for i in range(2)]
    real_update = env.subscriptions.update
    failed: list[bool] = []

    async def failing_once(data: UpdateSubscriptionDto) -> SubscriptionDto:
        # the panel already took the bulk extend; the database write fails
        if not failed:
            failed.append(True)
            raise RuntimeError("database hiccup")
        return await real_update(data)

    monkeypatch.setattr(env.subscriptions, "update", failing_once)

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[t.id for t in targets], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 2
    assert env.calls[_BULK_EXTEND] == 1
    # the fallback pushes each row's absolute expiry once
    assert env.calls["PATCH /api/users"] == 2
    for target in targets:
        stored = await env.subscriptions.get_by_id(target.id)
        assert stored.expire_at == target.expire_at + timedelta(days=5)
        assert env.panel_expire_at(target.remnawave_user_id) == stored.expire_at


async def test_an_unanswered_bulk_extend_is_not_retried(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk_jobs, "_PANEL_RETRY_DELAY_S", 0.0)
    owner = await env.actor(Role.OWNER)
    targets = [await env.subscription(97_111 + i, _future()) for i in range(2)]
    real_bulk_extend = env.sdk.users_bulk_actions.bulk_extend_expiration_date

    async def applied_then_timed_out(body: Any) -> None:
        await real_bulk_extend(body)
        raise RemnawavePanelUnavailableError("read timeout")

    monkeypatch.setattr(
        env.sdk.users_bulk_actions, "bulk_extend_expiration_date", applied_then_timed_out
    )

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[t.id for t in targets], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 2
    assert env.calls[_BULK_EXTEND] == 1
    for target in targets:
        stored = await env.subscriptions.get_by_id(target.id)
        assert stored.expire_at == target.expire_at + timedelta(days=5)
        assert env.panel_expire_at(target.remnawave_user_id) == stored.expire_at


async def test_an_unanswered_bulk_extend_with_the_panel_still_down_fails_its_ids(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk_jobs, "_PANEL_RETRY_DELAY_S", 0.0)
    owner = await env.actor(Role.OWNER)
    targets = [await env.subscription(97_121 + i, _future()) for i in range(2)]
    real_bulk_extend = env.sdk.users_bulk_actions.bulk_extend_expiration_date
    warnings: list[str] = []
    sink = logger.add(lambda message: warnings.append(str(message)), level="WARNING")

    async def applied_then_timed_out(body: Any) -> None:
        await real_bulk_extend(body)
        raise RemnawavePanelUnavailableError("read timeout")

    async def down(*args: Any, **kwargs: Any) -> None:
        raise RemnawavePanelUnavailableError("down")

    monkeypatch.setattr(
        env.sdk.users_bulk_actions, "bulk_extend_expiration_date", applied_then_timed_out
    )
    monkeypatch.setattr(env.sdk.users, "update_user", down)

    try:
        started = await env.extend(
            owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[t.id for t in targets], days=5)
        )
        await env.drain()
    finally:
        logger.remove(sink)

    job = await env.job(started.job_id)
    assert (job.status, job.done, job.failed) == (BulkJobStatus.FAILED, 0, 2)
    assert sorted((f.id, f.code) for f in job.failures) == [
        (t.id, ErrorCode.REMNAWAVE_UNAVAILABLE) for t in targets
    ]
    assert any(
        str([t.id for t in targets]) in line and "[97121, 97122]" in line for line in warnings
    )
    phases = await env.events_of("SubscriptionBulkJobEvent")
    assert [(e.payload["phase"], e.payload["status"]) for e in phases] == [
        ("started", "QUEUED"),
        ("finished", "FAILED"),
    ]
    assert phases[1].payload["failed"] == 2


async def test_bulk_extend_routes_grace_rows_through_the_single_usecase(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.actor(Role.OWNER)
    await SettingsRepository(env.session).update_grace_settings(
        UpdateGraceSettingsDto(
            enabled=True,
            traffic_limit_mb=512,
            traffic_limit_strategy=TrafficLimitStrategy.DAY,
            tag="GRACE",
            duration_days=3,
            fields_set=frozenset(
                {"enabled", "traffic_limit_mb", "traffic_limit_strategy", "tag", "duration_days"}
            ),
        )
    )
    plain = await env.subscription(97_041, _future())
    grace = await env.subscription(
        97_042, datetime_now() - timedelta(days=1), SubscriptionStatus.EXPIRED
    )
    grace_until = truncate_to_ms(_future(2))
    env.store[97_042] = _user_payload(
        user_id=97_042,
        username="rs_97042",
        expire_at=grace_until,
        traffic_limit_bytes=512 * MB_TO_BYTES,
        traffic_limit_strategy="DAY",
    )
    grace = await env.subscriptions.set_grace_until(grace.id, grace_until)
    await env.session.commit()
    bulk_ids: list[list[int]] = []
    real_bulk_extend = env.sdk.users_bulk_actions.bulk_extend_expiration_date

    async def recording(body: Any) -> None:
        bulk_ids.append(body.user_ids)
        await real_bulk_extend(body)

    monkeypatch.setattr(env.sdk.users_bulk_actions, "bulk_extend_expiration_date", recording)

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[plain.id, grace.id], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 2
    assert bulk_ids == [[97_041]]
    edits = await env.events_of("SubscriptionEditedEvent")
    assert [e.ip_address for e in edits] == [_IP, _IP]
    stored = await env.subscriptions.get_by_id(grace.id)
    assert stored.grace_until is None
    assert stored.expire_at == grace.expire_at + timedelta(days=5)
    assert env.panel_expire_at(97_042) == stored.expire_at


async def test_bulk_extend_after_grace_ended_lands_on_the_same_date(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    plain = await env.subscription(97_141, _future())
    lapsed = await env.subscription(
        97_142, datetime_now() - timedelta(days=4), SubscriptionStatus.EXPIRED
    )
    grace_end = truncate_to_ms(datetime_now() - timedelta(days=1))
    await env.subscriptions.set_grace_until(lapsed.id, grace_end)
    await env.subscriptions.end_grace(lapsed.id)
    await env.session.commit()
    # the panel refuses a past expiry, so it kept the grace end
    env.store[97_142]["expireAt"] = grace_end.isoformat()

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[plain.id, lapsed.id], days=10)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 2
    stored = await env.subscriptions.get_by_id(lapsed.id)
    assert stored.expire_at == lapsed.expire_at + timedelta(days=10)
    assert env.panel_expire_at(97_142) == stored.expire_at
    assert stored.status is SubscriptionStatus.ACTIVE
    assert env.store[97_142]["status"] == "ACTIVE"


async def test_bulk_extend_of_a_row_awaiting_its_panel_restore(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    waiting = await env.subscription(97_151, _future())
    await env.subscriptions.mark_panel_restore_due(waiting.id, datetime_now())
    await env.session.commit()
    # a renewal whose push failed: the panel is behind the row, still switched off
    env.store[97_151] |= {
        "expireAt": (datetime_now() - timedelta(days=3)).isoformat(),
        "status": "DISABLED",
    }

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[waiting.id], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 1
    stored = await env.subscriptions.get_by_id(waiting.id)
    assert stored.expire_at == waiting.expire_at + timedelta(days=5)
    assert env.panel_expire_at(97_151) == stored.expire_at
    assert stored.status is SubscriptionStatus.ACTIVE
    assert env.store[97_151]["status"] == "ACTIVE"


async def _switched_off(env: _Env, panel_id: int, *, by_rule: bool) -> SubscriptionDto:
    subscription = await env.subscription(
        panel_id, datetime_now() - timedelta(days=2), SubscriptionStatus.DISABLED
    )
    if by_rule:
        await env.subscriptions.add_switch_off(
            subscription.id, SwitchOffSource.EXPIRY, now=datetime_now()
        )
        await env.subscriptions.set_expiry_disable_handled_at(subscription.id, datetime_now())
    await env.session.commit()
    env.store[panel_id]["status"] = "DISABLED"
    return subscription


async def test_bulk_extend_switches_on_only_what_the_expiry_rule_switched_off(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    by_rule = await _switched_off(env, 97_161, by_rule=True)
    by_admin = await _switched_off(env, 97_162, by_rule=False)

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[by_rule.id, by_admin.id], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 2
    for target, status in (
        (by_rule, SubscriptionStatus.ACTIVE),
        (by_admin, SubscriptionStatus.DISABLED),
    ):
        stored = await env.subscriptions.get_by_id(target.id)
        assert stored.expire_at == target.expire_at + timedelta(days=5)
        assert env.panel_expire_at(target.remnawave_user_id) == stored.expire_at
        assert stored.status is status
        assert stored.expiry_disabled_at is None
        assert env.store[target.remnawave_user_id]["status"] == status.value


async def test_bulk_extend_keeps_a_paused_subscription_off(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    target = await _switched_off(env, 97_165, by_rule=True)
    await env.subscriptions.add_switch_off(
        target.id, SwitchOffSource.ADMIN, now=datetime_now(), reason=HoldReason.OTHER
    )
    await env.session.commit()

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 1
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.expire_at == target.expire_at + timedelta(days=5)
    assert env.panel_expire_at(97_165) == stored.expire_at
    # the term runs again, the pause still holds
    assert [off.source for off in stored.switch_offs] == [SwitchOffSource.ADMIN]
    assert stored.status is SubscriptionStatus.DISABLED
    assert env.store[97_165]["status"] == "DISABLED"


async def test_a_failed_switch_on_leaves_the_subscription_to_the_expiry_rule(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.actor(Role.OWNER)
    target = await _switched_off(env, 97_171, by_rule=True)

    # after the panel took the push
    monkeypatch.setattr(env.lifecycle, "sync_status", _failing_once(env.lifecycle.sync_status))

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).failed == 1
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.disabled_by_expiry
    assert stored.expire_at == target.expire_at
    assert env.store[97_171]["status"] == "DISABLED"


async def _claimed(env: _Env, panel_id: int) -> SubscriptionDto:
    """The expiry rule has marked the row and its panel call is on the way."""
    subscription = await env.subscription(
        panel_id, datetime_now() - timedelta(days=4), SubscriptionStatus.EXPIRED
    )
    await env.subscriptions.add_switch_off(
        subscription.id, SwitchOffSource.EXPIRY, now=datetime_now()
    )
    await env.subscriptions.set_expiry_disable_handled_at(subscription.id, datetime_now())
    await env.session.commit()
    env.store[panel_id]["status"] = "DISABLED"
    return subscription


async def test_bulk_extend_switches_on_what_the_expiry_rule_is_switching_off(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    target = await _claimed(env, 97_163)

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=10)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 1
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.status is SubscriptionStatus.ACTIVE
    assert stored.expiry_disabled_at is None
    assert env.store[97_163]["status"] == "ACTIVE"
    assert env.panel_expire_at(97_163) == stored.expire_at == target.expire_at + timedelta(days=10)


@pytest.mark.parametrize("off_lands_first", [True, False])
async def test_the_expiry_rule_finishing_after_a_bulk_extend_leaves_it_on(
    env: _Env, monkeypatch: pytest.MonkeyPatch, off_lands_first: bool
) -> None:
    owner = await env.actor(Role.OWNER)
    settings = SettingsRepository(env.session)
    await settings.update_grace_settings(
        UpdateGraceSettingsDto(
            expiry_disable_enabled=True,
            expiry_disable_after_days=3,
            fields_set=frozenset({"expiry_disable_enabled", "expiry_disable_after_days"}),
        )
    )
    target = await env.subscription(
        97_164, datetime_now() - timedelta(days=4), SubscriptionStatus.EXPIRED
    )
    real_disable = env.sdk.users.disable_user
    jobs: list[Optional[str]] = []

    async def extended_meanwhile(panel_id: int) -> Any:
        answer = await real_disable(panel_id) if off_lands_first else None
        started = await env.extend(
            owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=10)
        )
        jobs.append(started.job_id)
        await env.drain()
        return answer or await real_disable(panel_id)

    monkeypatch.setattr(env.sdk.users, "disable_user", extended_meanwhile)

    await DisableExpiredSubscriptionUseCase(
        env.subscriptions,
        settings,
        env.lifecycle,
        make_switch_offs(env.session, env.sdk, env.uow),
        env.sdk,
        env.uow,
        env.events,
    ).system(target.id)

    assert (await env.job(jobs[0])).done == 1
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.status is SubscriptionStatus.ACTIVE
    assert stored.expire_at == target.expire_at + timedelta(days=10)
    # an enable the panel refuses is left to the restore cron
    assert env.store[97_164]["status"] == "ACTIVE"


async def test_a_failed_extend_of_a_row_being_switched_off_leaves_it_off(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.actor(Role.OWNER)
    target = await _claimed(env, 97_172)
    # after the panel took the push
    monkeypatch.setattr(env.lifecycle, "sync_status", _failing_once(env.lifecycle.sync_status))

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=10)
    )
    await env.drain()

    assert (await env.job(started.job_id)).failed == 1
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.disabled_by_expiry
    assert stored.expire_at == target.expire_at
    assert env.store[97_172]["status"] == "DISABLED"


async def _renewed_on_the_panel(env: _Env, target: SubscriptionDto) -> datetime:
    """A paid renewal writes its expiry to the panel before it locks the row."""
    paid_to = truncate_to_ms(_future(40))
    await env.sdk.users.update_user(
        UpdateUserRequestDto(id=target.remnawave_user_id, expire_at=paid_to)
    )
    return paid_to


@pytest.mark.parametrize("kind", ["switched_off", "in_grace", "after_grace"])
async def test_bulk_extend_leaves_a_renewal_in_flight_alone(env: _Env, kind: str) -> None:
    owner = await env.actor(Role.OWNER)
    target = await _switched_off(env, 97_201, by_rule=kind == "switched_off")
    if kind != "switched_off":
        await env.subscriptions.set_grace_until(target.id, _future(1))
    if kind == "after_grace":
        await env.subscriptions.end_grace(target.id)
    await env.session.commit()
    paid_to = await _renewed_on_the_panel(env, target)

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5)
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.status, job.skipped) == (BulkJobStatus.DONE, 1)
    assert [(f.id, f.code) for f in job.failures] == [
        (target.id, ErrorCode.PURCHASE_IN_PROGRESS.value)
    ]
    assert env.panel_expire_at(97_201) == paid_to
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.expire_at == target.expire_at
    assert stored.status is target.status


async def test_days_added_to_a_renewal_in_flight_by_a_failed_batch_are_not_called_skipped(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.actor(Role.OWNER)
    target = await env.subscription(97_202, _future())
    paid_to = await _renewed_on_the_panel(env, target)
    # the panel took the batch, the database write failed
    monkeypatch.setattr(env.subscriptions, "update", _failing_once(env.subscriptions.update))

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5)
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.skipped, job.failed) == (0, 0, 1)
    assert [f.code for f in job.failures] == [ErrorCode.REMNAWAVE_UNAVAILABLE.value]
    # relative days: on top of the paid term, not over it
    assert env.panel_expire_at(97_202) == paid_to + timedelta(days=5)


async def test_days_the_panel_took_without_an_answer_are_not_added_again(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.actor(Role.OWNER)
    target = await _switched_off(env, 97_181, by_rule=True)
    real_update = env.sdk.users.update_user
    unanswered: list[bool] = []

    async def applied_then_timed_out(body: Any) -> Any:
        answer = await real_update(body)
        if not unanswered:
            unanswered.append(True)
            raise RemnawavePanelUnavailableError("read timeout")
        return answer

    real_extend_one = env.single_extend._execute

    async def after_the_echo(*args: Any) -> SubscriptionDto:
        # the panel's webhook about the write arrives while the lane waits
        if unanswered:
            async with env.uow:
                await env.lifecycle.sync_status(target.id, SubscriptionStatus.ACTIVE)
                await env.lifecycle.sync_expire_at(target.id, env.panel_expire_at(97_181))
        return await real_extend_one(*args)

    monkeypatch.setattr(env.sdk.users, "update_user", applied_then_timed_out)
    monkeypatch.setattr(env.single_extend, "_execute", after_the_echo)
    monkeypatch.setattr(bulk_jobs, "_PANEL_RETRY_DELAY_S", 0.0)

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5)
    )
    await env.drain()

    assert (await env.job(started.job_id)).done == 1
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.expire_at == target.expire_at + timedelta(days=5)
    assert env.panel_expire_at(97_181) == stored.expire_at


@pytest.mark.parametrize("synced", [True, False])
async def test_an_unanswered_bulk_extend_never_counts_from_a_moved_date(
    env: _Env, monkeypatch: pytest.MonkeyPatch, synced: bool
) -> None:
    owner = await env.actor(Role.OWNER)
    target = await env.subscription(97_191, _future())
    real_bulk_extend = env.sdk.users_bulk_actions.bulk_extend_expiration_date
    moved_by = timedelta(days=5 if synced else 35)

    async def applied_then_timed_out(body: Any) -> None:
        await real_bulk_extend(body)
        raise RemnawavePanelUnavailableError("read timeout")

    real_extend_one = env.single_extend._execute

    async def after_another_write(*args: Any) -> SubscriptionDto:
        async with env.uow:
            await env.lifecycle.sync_expire_at(target.id, target.expire_at + moved_by)
        return await real_extend_one(*args)

    monkeypatch.setattr(
        env.sdk.users_bulk_actions, "bulk_extend_expiration_date", applied_then_timed_out
    )
    monkeypatch.setattr(env.single_extend, "_execute", after_another_write)

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5)
    )
    await env.drain()

    job = await env.job(started.job_id)
    # a sync brought our own days in; a renewal on top leaves it unknown whether they count
    assert (job.done, job.failed) == ((1, 0) if synced else (0, 1))
    stored = await env.subscriptions.get_by_id(target.id)
    assert stored.expire_at == target.expire_at + moved_by


async def test_bulk_extend_skips_unlimited_and_still_past(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    unlimited = await env.subscription(97_051, expiry_after(datetime_now(), 0, exact_days=True))
    past = await env.subscription(
        97_052, datetime_now() - timedelta(days=30), SubscriptionStatus.EXPIRED
    )

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[unlimited.id, past.id], days=5)
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.skipped) == (0, 2)
    assert sorted((f.id, f.code) for f in job.failures) == [
        (unlimited.id, ErrorCode.SUBSCRIPTION_UNLIMITED.value),
        (past.id, ErrorCode.SUBSCRIPTION_EXPIRE_AT_IN_PAST.value),
    ]
    assert env.calls[_BULK_EXTEND] == 0


async def test_bulk_extend_redelivered_lane_adds_days_once(
    env: _Env, redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lanes(monkeypatch, 2)
    owner = await env.actor(Role.OWNER)
    first = await env.subscription(97_061, _future())
    second = await env.subscription(97_062, _future())

    started = await env.extend(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[first.id, second.id], days=5)
    )
    assert started.job_id is not None
    env.lanes.messages.clear()
    await env.lane.system(RunSubscriptionBulkLaneDto(job_id=started.job_id, lane=0))
    # the worker died before acking: the same chunk comes again from its start
    await redis.hset(bulk_jobs._job_key(started.job_id), "cursor:0", "0")  # type: ignore[misc]
    await env.lane.system(RunSubscriptionBulkLaneDto(job_id=started.job_id, lane=0))
    await env.lane.system(RunSubscriptionBulkLaneDto(job_id=started.job_id, lane=1))

    assert (await env.job(started.job_id)).status is BulkJobStatus.DONE
    for target in (first, second):
        stored = await env.subscriptions.get_by_id(target.id)
        assert stored.expire_at == target.expire_at + timedelta(days=5)
        assert env.panel_expire_at(target.remnawave_user_id) == stored.expire_at


async def test_bulk_by_filter_skips_hidden_staff(env: _Env) -> None:
    admin = await env.actor(
        Role.ADMIN, grants=["SUBSCRIPTIONS_BULK_EXTEND", "SUBSCRIPTIONS_UPDATE"]
    )
    await env.subscription(97_071, _future(), owner_role=Role.ADMIN)
    await env.subscription(97_072, _future())

    preview = await env.extend(
        admin,
        StartSubscriptionBulkJobDto(
            client_ip=_IP, filter=SubscriptionBulkFilterDto(), days=5, dry_run=True
        ),
    )

    assert preview.total == 1


async def test_empty_filter_is_refused_for_delete(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)

    with pytest.raises(ValidationError) as error:
        await env.delete(
            owner, StartSubscriptionBulkJobDto(client_ip=_IP, filter=SubscriptionBulkFilterDto())
        )

    assert error.value.code is ErrorCode.BULK_FILTER_REQUIRED


async def test_ids_and_filter_together_are_refused(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)

    with pytest.raises(ValidationError) as error:
        await env.extend(
            owner,
            StartSubscriptionBulkJobDto(
                client_ip=_IP, ids=[1], filter=SubscriptionBulkFilterDto(user_id=1), days=5
            ),
        )

    assert error.value.code is ErrorCode.REQUEST_INVALID


async def test_dry_run_counts_without_starting(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)
    await env.subscription(97_081, _future())
    await env.subscription(97_082, _future())

    preview = await env.delete(
        owner,
        StartSubscriptionBulkJobDto(
            client_ip=_IP,
            filter=SubscriptionBulkFilterDto(status=SubscriptionStatus.ACTIVE),
            dry_run=True,
        ),
    )

    assert (preview.status, preview.job_id, preview.total) == (BulkJobStatus.DRY_RUN, None, 2)
    assert env.lanes.messages == []
    assert await env.events_of("SubscriptionBulkJobEvent") == []
    # the slot is free: a real job starts
    started = await env.delete(owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[1]))
    assert started.job_id is not None


async def test_start_needs_the_single_permission(env: _Env, redis: Redis) -> None:
    admin = await env.actor(
        Role.ADMIN, grants=["SUBSCRIPTIONS_BULK_DELETE"], revokes=["SUBSCRIPTIONS_DELETE"]
    )
    target = await env.subscription(97_091, _future())

    with pytest.raises(PermissionDeniedError):
        await env.delete(admin, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id]))

    assert await redis.keys("*bulk*") == []


async def test_a_filter_matching_nothing_finishes_and_frees_the_slot(env: _Env) -> None:
    owner = await env.actor(Role.OWNER)

    started = await env.extend(
        owner,
        StartSubscriptionBulkJobDto(
            client_ip=_IP, filter=SubscriptionBulkFilterDto(user_id=2_000_000_000), days=5
        ),
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.status, job.total) == (BulkJobStatus.DONE, 0)
    assert (await env.delete(owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[1]))).job_id


class _FailingDispatch(RecordingDispatch):
    def __init__(self, fail_on: int) -> None:
        super().__init__()
        self._fail_on = fail_on

    async def kiq(self, **kwargs: Any) -> None:
        if len(self.messages) == self._fail_on:
            raise ConnectionError("broker down")
        await super().kiq(**kwargs)


async def test_a_start_that_queued_no_lane_is_an_error_and_frees_the_slot(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk_jobs, "_QUEUE_RETRY_DELAY_S", 0.0)
    owner = await env.actor(Role.OWNER)
    target = await env.subscription(97_131, _future())
    data = StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5)
    start = StartSubscriptionBulkExtendUseCase(
        env.redis, env.subscriptions, env.uow, env.events, _FailingDispatch(0)
    )

    with pytest.raises(ConnectionError):
        await start(owner, data)

    assert await _bulk_phases(env) == [("started", "QUEUED"), ("finished", "FAILED")]
    assert (await env.extend(owner, data)).status is BulkJobStatus.QUEUED


async def test_a_start_that_failed_after_a_lane_worked_answers_with_the_failed_job(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lanes(monkeypatch, 3)
    monkeypatch.setattr(bulk_jobs, "_QUEUE_RETRY_DELAY_S", 0.0)
    owner = await env.actor(Role.OWNER)
    targets = [await env.subscription(97_132 + i, _future()) for i in range(3)]

    class _WorkedAtOnce(_FailingDispatch):
        async def kiq(self, **kwargs: Any) -> None:
            await super().kiq(**kwargs)
            if kwargs["lane"] == 0:
                await env.lane.system(RunSubscriptionBulkLaneDto(**kwargs))

    env.lanes = _WorkedAtOnce(2)
    start = StartSubscriptionBulkExtendUseCase(
        env.redis, env.subscriptions, env.uow, env.events, env.lanes
    )

    job = await start(
        owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[t.id for t in targets], days=5)
    )
    # the lane that got queued stops by the job's status
    await env.drain()

    assert (job.status, job.total, job.done) == (BulkJobStatus.FAILED, 3, 1)
    assert await env.job(job.job_id) == job
    for target, days in zip(targets, (5, 0, 0), strict=True):
        stored = await env.subscriptions.get_by_id(target.id)
        assert stored.expire_at == target.expire_at + timedelta(days=days)
    assert await _bulk_phases(env) == [("started", "QUEUED"), ("finished", "FAILED")]


async def test_a_start_that_failed_is_marked_failed_past_a_redis_blip(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lanes(monkeypatch, 3)
    monkeypatch.setattr(bulk_jobs, "_QUEUE_RETRY_DELAY_S", 0.0)
    owner = await env.actor(Role.OWNER)
    target = await env.subscription(97_141, _future())
    fail, calls = bulk_jobs.fail_bulk_job, 0

    async def refused_once(*args: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RedisConnectionError("redis down")
        return await fail(*args)

    monkeypatch.setattr(bulk_jobs, "fail_bulk_job", refused_once)
    start = StartSubscriptionBulkExtendUseCase(
        env.redis, env.subscriptions, env.uow, env.events, _FailingDispatch(2)
    )

    job = await start(owner, StartSubscriptionBulkJobDto(client_ip=_IP, ids=[target.id], days=5))

    assert job.status is BulkJobStatus.FAILED
    assert await _bulk_phases(env) == [("started", "QUEUED"), ("finished", "FAILED")]


async def _bulk_phases(env: _Env) -> list[tuple[str, str]]:
    phases = await env.events_of("SubscriptionBulkJobEvent")
    return [(e.payload["phase"], e.payload["status"]) for e in phases]

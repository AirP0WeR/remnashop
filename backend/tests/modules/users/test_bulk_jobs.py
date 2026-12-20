import secrets
from collections import Counter
from datetime import timedelta
from typing import Final, Optional

import httpx
import pytest
from redis.asyncio import Redis
from remnapy import RemnawaveSDK
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import bulk_jobs
from app.core.actor import SyntheticActor
from app.core.bulk_jobs import BulkJobDto, BulkJobStatus
from app.core.db.models import EventOutboxEntry
from app.core.db.uow import UnitOfWork
from app.core.enums import Role, SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.event_bus import EventBus
from app.core.exceptions import ValidationError
from app.core.outbox_event_publisher import OutboxEventPublisher
from app.core.security.permissions import expand_token_scopes
from app.core.utils.time import datetime_now, truncate_to_ms
from app.modules.api_tokens import ApiTokenRepository
from app.modules.api_tokens.dto import CreateApiTokenDto
from app.modules.auth.repository import SessionRepository
from app.modules.blacklist import BlacklistKind, BlacklistRepository
from app.modules.event_log.outbox_repository import EventOutboxRepository
from app.modules.event_log.repository import EventLogRepository
from app.modules.event_log.usecases import ProcessOutboxEntryUseCase
from app.modules.passkeys.repository import PasskeyRepository
from app.modules.saved_methods import SavedMethodRepository
from app.modules.subscriptions.dto import CreateSubscriptionDto
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.revoker import PanelSubscriptionRevoker
from app.modules.users import BulkAuthority
from app.modules.users.dto import (
    BlacklistMatchOrigin,
    CreateUserDto,
    RunUserBulkLaneDto,
    StartUserBulkJobDto,
    UserBulkFilterDto,
    UserDto,
)
from app.modules.users.repository import UserRepository
from app.modules.users.usecases import (
    BlockUserUseCase,
    DeleteUserUseCase,
    RunUserBulkLaneUseCase,
    StartUserBulkBlockUseCase,
    StartUserBulkDeleteUseCase,
    StartUserBulkUnblockUseCase,
    UnblockUserUseCase,
)
from tests.fakes.dispatch import RecordingDispatch
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.remnawave import FakeUserStore, _user_payload, make_fake_remnawave_transport
from tests.modules.subscriptions.factories import make_plan_snapshot
from tests.statements import record_statements

_BULK_DELETE: Final[str] = "POST /api/users/bulk/delete"
_IP: Final[str] = "10.0.0.7"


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
        self.store = store
        self.calls = calls
        self.users = UserRepository(session)
        self.subscriptions = SubscriptionRepository(session)
        self.blacklist = BlacklistRepository(session)
        self.tokens = ApiTokenRepository(session)
        self.uow = UnitOfWork(session)
        self.outbox_kicks = RecordingDispatch()
        self.events = OutboxEventPublisher(self.uow, self.outbox_kicks)
        self.lanes = RecordingDispatch()
        sessions = SessionRepository(session)
        passkeys = PasskeyRepository(session)
        cards = SavedMethodRepository(session)
        revoker = PanelSubscriptionRevoker(self.subscriptions, remnawave_sdk)
        self.lane = RunUserBulkLaneUseCase(
            redis,
            self.users,
            sessions,
            passkeys,
            cards,
            revoker,
            self.events,
            self.uow,
            DeleteUserUseCase(
                self.users, self.uow, self.events, revoker, sessions, passkeys, cards
            ),
            BlockUserUseCase(self.users, self.blacklist, self.uow, self.events, sessions, passkeys),
            UnblockUserUseCase(self.users, self.blacklist, self.uow, self.events),
            self.blacklist,
            BulkAuthority(self.users, self.tokens, self.uow),
            self.lanes,
        )
        start_args = (redis, self.users, self.blacklist, self.uow, self.events, self.lanes)
        self.delete = StartUserBulkDeleteUseCase(*start_args)
        self.block = StartUserBulkBlockUseCase(*start_args)
        self.unblock = StartUserBulkUnblockUseCase(*start_args)

    async def drain(self) -> None:
        while self.lanes.messages:
            await self.lane.system(RunUserBulkLaneDto(**self.lanes.messages.pop(0)))

    async def job(self, job_id: Optional[str]) -> BulkJobDto:
        assert job_id is not None
        return await bulk_jobs.read_bulk_job(self.redis, "users", job_id)

    async def user(
        self,
        name: str,
        role: Role = Role.USER,
        *,
        telegram_id: Optional[int] = None,
        email: Optional[str] = None,
        is_blocked: bool = False,
        grants: Optional[list[str]] = None,
    ) -> UserDto:
        user = await self.users.create(
            CreateUserDto(
                name=name,
                role=role,
                telegram_id=telegram_id,
                email=email,
                is_blocked=is_blocked,
                login=name.lower() if role is not Role.USER else None,
                permission_grants=grants,
            )
        )
        await self.session.commit()
        return user

    async def token(self, *scopes: str) -> SyntheticActor:
        token = await self.tokens.create(
            CreateApiTokenDto(
                name="bulk",
                scopes=list(scopes),
                token_hash=secrets.token_hex(32),
                created_by_user_id=None,
                expires_at=None,
            )
        )
        await self.session.commit()
        return SyntheticActor(
            id=0,
            role=Role.USER,
            name="API Token: bulk",
            is_privileged=True,
            log="[api_token:bulk]",
            permission_grants=[p.value for p in expand_token_scopes(list(scopes))],
            token_id=token.id,
        )

    async def subscription_for(self, user: UserDto, panel_id: int) -> int:
        expire_at = truncate_to_ms(datetime_now() + timedelta(days=30))
        subscription = await self.subscriptions.create(
            CreateSubscriptionDto(
                user_id=user.id,
                remnawave_user_id=panel_id,
                status=SubscriptionStatus.ACTIVE,
                is_trial=False,
                traffic_limit=100,
                device_limit=3,
                expire_at=expire_at,
                url=f"https://example.com/sub/{panel_id}",
                plan_snapshot=make_plan_snapshot(),
            )
        )
        self.store[panel_id] = _user_payload(
            user_id=panel_id, username=f"rs_{panel_id}", expire_at=expire_at
        )
        await self.session.commit()
        return subscription.id

    async def stored(self, user_id: int) -> UserDto:
        user = await self.users.find_by_id(user_id)
        assert user is not None
        return user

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


@pytest.fixture(autouse=True)
def _one_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    # one lane: the chunk holds every id of the job
    monkeypatch.setattr(bulk_jobs, "LANES", 1)


async def test_bulk_delete_by_ids_anonymizes_customers_with_one_panel_call(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)
    first = await env.user("First", telegram_id=98_001)
    second = await env.user("Second", telegram_id=98_002)
    subscription_ids = [
        await env.subscription_for(first, 98_101),
        await env.subscription_for(first, 98_102),
        await env.subscription_for(second, 98_103),
    ]

    started = await env.delete(owner, StartUserBulkJobDto(ids=[first.id, second.id], client_ip=_IP))
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.status, job.total, job.done) == (BulkJobStatus.DONE, 2, 2)
    for target in (first, second):
        stored = await env.stored(target.id)
        assert stored.deleted_at is not None
        assert stored.telegram_id is None
    for subscription_id in subscription_ids:
        stored_subscription = await env.subscriptions.get_by_id(subscription_id)
        assert stored_subscription.status is SubscriptionStatus.DELETED
    assert not {98_101, 98_102, 98_103} & env.store.keys()
    assert env.calls[_BULK_DELETE] == 1
    assert not [call for call in env.calls if call.startswith("DELETE ")]
    deleted = await env.events_of("UserDeletedEvent")
    assert [(e.actor_id, e.ip_address, e.bulk_job_id) for e in deleted] == [
        (owner.id, _IP, started.job_id)
    ] * 2
    phases = await env.events_of("UserBulkJobEvent")
    assert [
        (e.payload["phase"], e.payload["bulk_action"], e.payload["status"]) for e in phases
    ] == [
        ("started", "delete", "QUEUED"),
        ("finished", "delete", "DONE"),
    ]


async def test_a_failing_delete_batch_rolls_back_and_retries_one_by_one(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await env.user("Owner", Role.OWNER)
    first = await env.user("First")
    second = await env.user("Second")
    first_subscription = await env.subscription_for(first, 98_201)
    second_subscription = await env.subscription_for(second, 98_202)
    real_anonymize = env.users.anonymize
    seen: list[int] = []

    async def failing_once(user_id: int) -> Optional[UserDto]:
        seen.append(user_id)
        if len(seen) == 2:
            raise RuntimeError("database hiccup")
        return await real_anonymize(user_id)

    monkeypatch.setattr(env.users, "anonymize", failing_once)

    started = await env.delete(owner, StartUserBulkJobDto(ids=[first.id, second.id], client_ip=_IP))
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.failed) == (2, 0)
    for target in (first, second):
        stored = await env.stored(target.id)
        assert stored.deleted_at is not None
    for subscription_id, panel_id in (
        (first_subscription, 98_201),
        (second_subscription, 98_202),
    ):
        stored_subscription = await env.subscriptions.get_by_id(subscription_id)
        # never DELETED while its panel user still works
        assert stored_subscription.status is SubscriptionStatus.DELETED
        assert panel_id not in env.store
    assert len(await env.events_of("UserDeletedEvent")) == 2


async def test_bulk_delete_skips_staff_and_self(env: _Env) -> None:
    actor = await env.user("Self", Role.ADMIN, grants=["USERS_BULK_DELETE", "USERS_DELETE"])
    admin = await env.user("Admin", Role.ADMIN)

    started = await env.delete(actor, StartUserBulkJobDto(ids=[actor.id, admin.id], client_ip=_IP))
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.skipped) == (0, 2)
    assert sorted((f.id, f.code) for f in job.failures) == sorted(
        [
            (actor.id, ErrorCode.USER_NOT_DELETABLE),
            (admin.id, ErrorCode.USER_NOT_DELETABLE),
        ]
    )
    assert (await env.stored(admin.id)).deleted_at is None


@pytest.mark.parametrize("action", ["delete", "block"])
async def test_empty_filter_is_refused_for_delete_and_block(env: _Env, action: str) -> None:
    owner = await env.user("Owner", Role.OWNER)
    start = env.delete if action == "delete" else env.block

    with pytest.raises(ValidationError) as error:
        await start(owner, StartUserBulkJobDto(filter=UserBulkFilterDto(), client_ip=_IP))

    assert error.value.code is ErrorCode.BULK_FILTER_REQUIRED


async def test_unblock_by_an_empty_filter_selects_only_blocked_customers(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)
    await env.user("Blocked", is_blocked=True)
    await env.user("Active")

    preview = await env.unblock(
        owner, StartUserBulkJobDto(filter=UserBulkFilterDto(), dry_run=True, client_ip=_IP)
    )

    assert (preview.status, preview.total) == (BulkJobStatus.DRY_RUN, 1)


async def test_block_by_filter_selects_only_unblocked_customers(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)
    await env.user("Blocked Bulkfilter", is_blocked=True)
    await env.user("Active Bulkfilter")

    preview = await env.block(
        owner,
        StartUserBulkJobDto(
            filter=UserBulkFilterDto(search="Bulkfilter"), dry_run=True, client_ip=_IP
        ),
    )

    assert preview.total == 1


@pytest.mark.parametrize(
    ("action", "filter_"),
    [
        ("unblock", UserBulkFilterDto(is_blocked=False)),
        ("block", UserBulkFilterDto(is_blocked=True)),
        ("block", UserBulkFilterDto(blocked_by=BlacklistMatchOrigin.MANUAL)),
    ],
)
async def test_a_filter_contradicting_the_action_selects_nobody(
    env: _Env, action: str, filter_: UserBulkFilterDto
) -> None:
    owner = await env.user("Owner", Role.OWNER)
    await env.user("Blocked", telegram_id=98_501, is_blocked=True)
    await env.blacklist.add_entry(BlacklistKind.TELEGRAM_ID, "98501")
    await env.user("Active")
    await env.session.commit()
    start = env.unblock if action == "unblock" else env.block

    preview = await start(owner, StartUserBulkJobDto(filter=filter_, dry_run=True, client_ip=_IP))

    assert preview.total == 0


async def test_ids_and_filter_together_are_refused(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)

    with pytest.raises(ValidationError) as error:
        await env.block(
            owner,
            StartUserBulkJobDto(ids=[1], filter=UserBulkFilterDto(is_blocked=False), client_ip=_IP),
        )

    assert error.value.code is ErrorCode.REQUEST_INVALID


async def test_filter_never_selects_staff_or_deleted(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)
    await env.user("Admin", Role.ADMIN)
    customer = await env.user("Customer")
    gone = await env.user("Gone")
    await env.users.anonymize(gone.id)
    await env.session.commit()

    preview = await env.block(
        owner,
        StartUserBulkJobDto(
            filter=UserBulkFilterDto(is_blocked=False), dry_run=True, client_ip=_IP
        ),
    )
    started = await env.block(
        owner, StartUserBulkJobDto(filter=UserBulkFilterDto(is_blocked=False), client_ip=_IP)
    )
    await env.drain()

    assert preview.total == 1
    assert (await env.job(started.job_id)).done == 1
    assert (await env.stored(customer.id)).is_blocked
    assert not (await env.stored(owner.id)).is_blocked


async def test_bulk_block_blocks_and_blacklists_each(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)
    first = await env.user("First", telegram_id=98_301)
    second = await env.user("Second", email="second-bulk@example.com")

    started = await env.block(owner, StartUserBulkJobDto(ids=[first.id, second.id], client_ip=_IP))
    kicks_before = len(env.outbox_kicks.messages)
    await env.drain()

    assert (await env.job(started.job_id)).done == 2
    for target in (first, second):
        assert (await env.stored(target.id)).is_blocked
    origins = await env.blacklist.identity_origins()
    assert 98_301 in origins.telegram_ids
    assert "second-bulk@example.com" in origins.emails
    blocks = await env.events_of("UserBlockChangedEvent")
    assert [(e.payload["action"], e.ip_address) for e in blocks] == [("block", _IP)] * 2
    # one outbox kick for the chunk, one for the finish event
    assert len(env.outbox_kicks.messages) - kicks_before == 2


async def test_bulk_unblock_unblocks_and_clears_blacklist_entries(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)
    target = await env.user(
        "Blocked", telegram_id=98_401, email="blocked-bulk@example.com", is_blocked=True
    )
    await env.blacklist.add_entry(BlacklistKind.TELEGRAM_ID, "98401")
    await env.blacklist.add_entry(BlacklistKind.EMAIL, "blocked-bulk@example.com")
    await env.session.commit()

    started = await env.unblock(owner, StartUserBulkJobDto(ids=[target.id], client_ip=_IP))
    await env.drain()

    assert (await env.job(started.job_id)).done == 1
    assert not (await env.stored(target.id)).is_blocked
    origins = await env.blacklist.identity_origins()
    assert 98_401 not in origins.telegram_ids
    assert "blocked-bulk@example.com" not in origins.emails


@pytest.mark.parametrize("action", ["block", "unblock"])
async def test_a_batch_writes_the_blacklist_once(env: _Env, action: str) -> None:
    owner = await env.user("Owner", Role.OWNER)
    blocking = action == "block"
    customers = [
        await env.user(
            f"Customer{i}",
            telegram_id=98_600 + i,
            email=f"batch-{i}@example.com",
            is_blocked=not blocking,
        )
        for i in range(5)
    ]
    ids = [c.telegram_id for c in customers]
    emails = [c.email for c in customers]
    # blocking: one customer is listed already; unblocking: unrelated entries in between
    listed = customers[2:3] if blocking else customers
    for kind, values in (
        (BlacklistKind.TELEGRAM_ID, ["2", *(str(c.telegram_id) for c in listed), "1"]),
        (BlacklistKind.EMAIL, ["z@example.com", *(str(c.email) for c in listed), "a@example.com"]),
    ):
        for value in values:
            await env.blacklist.add_entry(kind, value)
    await env.session.commit()

    start = env.block if blocking else env.unblock
    started = await start(owner, StartUserBulkJobDto(ids=[c.id for c in customers], client_ip=_IP))
    with record_statements(env.session) as statements:
        await env.drain()

    assert (await env.job(started.job_id)).done == 5
    assert len([s for s in statements if s.startswith("UPDATE blacklist ")]) == 1
    env.session.expire_all()
    blacklist = await env.blacklist.get_blacklist()
    if blocking:
        assert blacklist.telegram_ids == [2, ids[2], 1, ids[0], ids[1], ids[3], ids[4]]
        assert blacklist.emails == [
            "z@example.com",
            emails[2],
            "a@example.com",
            *(emails[i] for i in (0, 1, 3, 4)),
        ]
    else:
        assert blacklist.telegram_ids == [2, 1]
        assert blacklist.emails == ["z@example.com", "a@example.com"]


@pytest.mark.parametrize("action", ["block", "unblock"])
async def test_a_batch_takes_the_permission_of_the_single_action(
    env: _Env, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    blocking = action == "block"
    # past the check at the start, so only the worker's own one is left
    start_class = StartUserBulkBlockUseCase if blocking else StartUserBulkUnblockUseCase
    monkeypatch.setattr(start_class, "item_permission", start_class.required_permission)
    target = await env.user("Target", telegram_id=98_701, is_blocked=not blocking)
    start = env.block if blocking else env.unblock

    started = await start(
        await env.token(f"USERS_BULK_{action.upper()}"),
        StartUserBulkJobDto(ids=[target.id], client_ip=_IP),
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.skipped) == (0, 1)
    assert [f.code for f in job.failures] == [ErrorCode.PERMISSION_DENIED]
    assert (await env.stored(target.id)).is_blocked is not blocking


@pytest.mark.parametrize("initiator", ["token", "staff"])
async def test_a_revoked_initiator_stops_the_job_at_the_next_chunk(
    env: _Env, monkeypatch: pytest.MonkeyPatch, initiator: str
) -> None:
    monkeypatch.setattr(bulk_jobs, "_LANE_CHUNK", 1)
    targets = [await env.user(f"Customer{i}") for i in range(3)]
    actor = (
        await env.token("USERS_BULK_BLOCK", "USERS_BLOCK")
        if initiator == "token"
        else await env.user("Admin", Role.ADMIN, grants=["USERS_BULK_BLOCK", "USERS_BLOCK"])
    )

    started = await env.block(
        actor, StartUserBulkJobDto(ids=[t.id for t in targets], client_ip=_IP)
    )
    await env.lane.system(RunUserBulkLaneDto(**env.lanes.messages.pop(0)))
    if initiator == "token":
        (listed,) = await env.tokens.list_not_revoked()
        await env.tokens.revoke_by_id(listed.id)
    else:
        await env.users.demote_from_admin(actor.id)
    await env.session.commit()
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.status, job.done, job.failed) == (BulkJobStatus.FAILED, 1, 0)
    assert [(await env.stored(t.id)).is_blocked for t in targets] == [True, False, False]
    assert await env.redis.get(bulk_jobs._SLOT_KEY) is None
    phases = await env.events_of("UserBulkJobEvent")
    assert [(e.payload["phase"], e.payload["status"]) for e in phases] == [
        ("started", "QUEUED"),
        ("finished", "FAILED"),
    ]


async def test_a_staff_id_in_a_block_batch_falls_back_and_skips_only_it(env: _Env) -> None:
    customers = [await env.user(f"Customer{i}", telegram_id=98_800 + i) for i in range(3)]
    admin = await env.user("Admin", Role.ADMIN, telegram_id=98_899, email="staff@example.com")
    ids = [customers[0].id, customers[1].id, admin.id, customers[2].id]

    started = await env.block(await env.token("*"), StartUserBulkJobDto(ids=ids, client_ip=_IP))
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.skipped) == (3, 1)
    assert [(f.id, f.code) for f in job.failures] == [(admin.id, ErrorCode.USER_NOT_FOUND)]
    for customer in customers:
        assert (await env.stored(customer.id)).is_blocked
    stored_admin = await env.stored(admin.id)
    assert (stored_admin.is_blocked, stored_admin.role) == (False, Role.ADMIN)
    blacklist = await env.blacklist.get_blacklist()
    assert (blacklist.telegram_ids, blacklist.emails) == ([98_800, 98_801, 98_802], [])
    blocks = await env.events_of("UserBlockChangedEvent")
    assert sorted(e.payload["target"]["id"] for e in blocks) == sorted(c.id for c in customers)


async def test_token_bulk_block_skips_staff_by_id(env: _Env) -> None:
    admin = await env.user("Admin", Role.ADMIN)

    started = await env.block(
        await env.token("*"), StartUserBulkJobDto(ids=[admin.id], client_ip=_IP)
    )
    await env.drain()

    job = await env.job(started.job_id)
    assert (job.done, job.skipped) == (0, 1)
    assert not (await env.stored(admin.id)).is_blocked


async def test_bulk_rows_are_hidden_from_the_log_but_shown_in_the_card(env: _Env) -> None:
    owner = await env.user("Owner", Role.OWNER)
    first = await env.user("First")
    second = await env.user("Second")

    await env.block(owner, StartUserBulkJobDto(ids=[first.id, second.id], client_ip=_IP))
    await env.drain()
    log = EventLogRepository(env.session)
    processor = ProcessOutboxEntryUseCase(
        EventOutboxRepository(env.session), log, EventBus(), env.uow, RecordingEventPublisher()
    )
    for entry in list(await env.session.scalars(select(EventOutboxEntry.id))):
        await processor.system(entry)

    shown, _ = await log.list()
    assert [entry.event_type for entry in shown] == ["UserBulkJobEvent"] * 2
    card, _ = await log.list(target_id=first.id)
    assert [entry.event_type for entry in card] == ["UserBlockChangedEvent"]

import json
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Optional
from uuid import uuid4

import httpx
import pytest
from redis.asyncio import Redis
from remnapy import RemnawaveSDK
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.db.models import EventOutboxEntry, Subscription, SubscriptionSwitchOff
from app.core.db.uow import UnitOfWork
from app.core.enums import Currency, Locale, PlanType, PurchaseType, Role, SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.panel_writes import PanelWriteRecorder
from app.core.ports import EventPublisher
from app.core.utils.time import datetime_now, truncate_to_ms
from app.modules.plans.dto import CreatePlanDto
from app.modules.plans.repository import PlanRepository
from app.modules.pricing.repository import PricingRepository
from app.modules.settings import SettingsRepository
from app.modules.subscriptions.credit_segment_repository import CreditSegmentRepository
from app.modules.subscriptions.dto import (
    CreateSubscriptionDto,
    HoldReason,
    LiftSubscriptionHoldDto,
    PlaceSubscriptionHoldDto,
    ProcessRemnawaveWebhookDto,
    PurchaseSubscriptionDto,
    SetSubscriptionEnabledDto,
    SubscriptionDto,
    SyncSubscriptionStatusDto,
)
from app.modules.subscriptions.events import SwitchOffLiftedBy, SwitchOffSource
from app.modules.subscriptions.idempotency_repository import PurchaseIdempotencyRepository
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.switch_offs import carry_switch_offs
from app.modules.subscriptions.usecases import (
    EndGraceUseCase,
    EnterGraceUseCase,
    ProcessRemnawaveWebhookUseCase,
    PublishPanelEventUseCase,
    PurchaseSubscriptionUseCase,
    SweepSubscriptionHoldsUseCase,
    SyncSubscriptionStatusUseCase,
    place_subscription_hold,
    sweep_subscription_holds,
)
from app.modules.users.dto import UserDto
from app.modules.users.repository import UserRepository
from tests.fakes.recurring import make_recurring_lifecycle
from tests.fakes.remnawave import FakeUserStore, _user_payload, make_fake_remnawave_transport
from tests.fakes.remnawave_webhook import user_event_payload
from tests.modules.subscriptions.factories import (
    admin_hold,
    create_subscription,
    make_eligibility,
    make_lift_hold,
    make_place_hold,
    make_plan_snapshot,
    make_set_enabled,
    snapshot_from_plan,
)

OWNER: Final[UserDto] = UserDto(login="owner", name="owner", role=Role.OWNER, language=Locale.EN)


async def _held(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    n: int,
    *,
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE,
    until_delta: Optional[timedelta] = timedelta(minutes=-1),
) -> SubscriptionDto:
    created = await create_subscription(
        subscription_repository,
        user_repository,
        telegram_id=7000 + n,
        remnawave_user_id=7000100 + n,
        status=status,
    )
    now = datetime_now()
    return await subscription_repository.add_switch_off(
        created.id,
        SwitchOffSource.ADMIN,
        now=now - timedelta(hours=1),
        until=None if until_delta is None else now + until_delta,
        reason=HoldReason.TORRENT,
        comment="note",
    )


async def test_set_and_clear_hold_round_trip(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    held = await _held(subscription_repository, user_repository, 1)
    assert held.admin_hold is not None
    assert admin_hold(held).created_at is not None and admin_hold(held).until is not None
    assert admin_hold(held).reason is HoldReason.TORRENT
    assert admin_hold(held).comment == "note"

    cleared = await subscription_repository.lift_switch_off(
        held.id, SwitchOffSource.ADMIN, lifted_by=SwitchOffLiftedBy.ADMIN, now=datetime_now()
    )
    assert cleared.admin_hold is None


async def test_list_due_holds_skips_open_ended_future_and_deleted(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    due = await _held(subscription_repository, user_repository, 2)
    await _held(subscription_repository, user_repository, 3, until_delta=None)
    await _held(subscription_repository, user_repository, 4, until_delta=timedelta(hours=1))
    deleted = await _held(subscription_repository, user_repository, 5)
    await subscription_repository.session.execute(
        text("UPDATE subscriptions SET status = 'DELETED' WHERE id = :id"), {"id": deleted.id}
    )

    result = await subscription_repository.list_due_admin_holds(datetime_now(), 10)

    assert [s.id for s in result] == [due.id]


def _service(repo: SubscriptionRepository) -> SubscriptionLifecycleService:
    return SubscriptionLifecycleService(repo, CreditSegmentRepository(repo.session))


async def test_sync_status_out_of_disabled_clears_hold(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    held = await _held(
        subscription_repository, user_repository, 6, status=SubscriptionStatus.DISABLED
    )

    async with uow:
        result = await _service(subscription_repository).sync_status(
            held.id, SubscriptionStatus.ACTIVE
        )

    assert result.admin_hold is None


async def test_sync_status_to_disabled_keeps_hold(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    held = await _held(subscription_repository, user_repository, 7)

    async with uow:
        result = await _service(subscription_repository).sync_status(
            held.id, SubscriptionStatus.DISABLED
        )

    assert result.status is SubscriptionStatus.DISABLED
    assert result.admin_hold is not None


async def test_refund_ending_a_held_term_keeps_hold(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    held = await _held(
        subscription_repository, user_repository, 10, status=SubscriptionStatus.DISABLED
    )
    days = (held.expire_at - datetime_now()).days + 2

    async with uow:
        result = await _service(subscription_repository).shorten_after_refund(
            held.id,
            days=days,
            payment_key=None,
            paid=Decimal(0),
            unlimited=False,
            now=datetime_now(),
        )

    assert result.status is SubscriptionStatus.DISABLED
    assert result.admin_hold is not None


async def test_mark_deleted_clears_hold(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    held = await _held(subscription_repository, user_repository, 8)

    deleted = await subscription_repository.mark_deleted(held.id)

    assert deleted.admin_hold is None


class _Panel:
    """Counts the shop's switch-off and switch-on calls to the panel."""

    def __init__(self, sdk: RemnawaveSDK, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[str] = []
        for name in ("disable_user", "enable_user", "update_user"):
            original = getattr(sdk.users, name)

            async def counted(*args: Any, _name: str = name, _call: Any = original) -> Any:
                self.calls.append(_name)
                return await _call(*args)

            monkeypatch.setattr(sdk.users, name, counted)


class _Holds:
    def __init__(
        self,
        session: AsyncSession,
        sdk: RemnawaveSDK,
        uow: UnitOfWork,
        publisher: EventPublisher,
    ) -> None:
        subscriptions = SubscriptionRepository(session)
        self.lifecycle = SubscriptionLifecycleService(
            subscriptions, CreditSegmentRepository(session)
        )
        self.place = make_place_hold(session, sdk, uow, publisher)
        self.set_enabled = make_set_enabled(session, sdk, uow, publisher)
        self.lift = make_lift_hold(session, sdk, uow, publisher)
        self.sweep = SweepSubscriptionHoldsUseCase(subscriptions, uow, self.lift)


def _holds(
    session: AsyncSession, sdk: RemnawaveSDK, uow: UnitOfWork, publisher: EventPublisher
) -> _Holds:
    return _Holds(session, sdk, uow, publisher)


@pytest.fixture
def holds(
    session: AsyncSession,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
) -> _Holds:
    return _holds(session, remnawave_sdk, uow, event_publisher)


async def _on_panel(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    store: FakeUserStore,
    panel_id: int,
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE,
) -> SubscriptionDto:
    expire_at = truncate_to_ms(datetime_now() + timedelta(days=30))
    subscription = await create_subscription(
        subscription_repository,
        user_repository,
        telegram_id=panel_id,
        remnawave_user_id=panel_id,
        status=status,
        expire_at=expire_at,
    )
    payload = _user_payload(user_id=panel_id, username=f"rs_{panel_id}", expire_at=expire_at)
    payload["status"] = status.value
    store[panel_id] = payload
    return subscription


def _hold(
    subscription_id: int,
    *,
    until: Optional[timedelta] = timedelta(hours=1),
    reason: HoldReason = HoldReason.TORRENT,
    comment: Optional[str] = "torrent seen",
) -> PlaceSubscriptionHoldDto:
    return PlaceSubscriptionHoldDto(
        subscription_id=subscription_id,
        until=None if until is None else datetime_now() + until,
        reason=reason,
        comment=comment,
    )


def _sources(subscription: SubscriptionDto) -> list[SwitchOffSource]:
    return sorted(off.source for off in subscription.switch_offs)


async def _hold_events(session: AsyncSession, subscription_id: int) -> list[dict[str, Any]]:
    result = await session.scalars(
        select(EventOutboxEntry.payload)
        .where(
            EventOutboxEntry.payload["subscription_id"].as_integer() == subscription_id,
            EventOutboxEntry.event_type == "SubscriptionSwitchOffEvent",
        )
        .order_by(EventOutboxEntry.id)
    )
    return list(result.all())


async def test_place_hold_disables_drops_connections_and_records(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_101)
    data = _hold(target.id)

    held = await holds.place(OWNER, data)

    assert remnawave_store[7_101]["status"] == "DISABLED"
    assert remnawave_store[7_101]["droppedConnections"] == 1
    assert held.status is SubscriptionStatus.DISABLED
    assert held.admin_hold is not None
    assert admin_hold(held).until == data.until
    assert admin_hold(held).reason is HoldReason.TORRENT
    assert admin_hold(held).comment == "torrent seen"
    events = await _hold_events(session, target.id)
    assert [e["action"] for e in events] == ["add"]
    assert events[0]["reason"] == "TORRENT"


async def test_place_hold_again_replaces_terms_without_panel_call(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_102)
    first = await holds.place(OWNER, _hold(target.id))
    panel = _Panel(remnawave_sdk, monkeypatch)

    again = await holds.place(
        OWNER, _hold(target.id, until=None, reason=HoldReason.SHARING, comment=None)
    )

    assert panel.calls == []
    assert remnawave_store[7_102]["droppedConnections"] == 1
    assert admin_hold(again).created_at == admin_hold(first).created_at
    assert admin_hold(again).until is None
    assert admin_hold(again).reason is HoldReason.SHARING
    assert admin_hold(again).comment is None
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add", "update"]


async def test_place_hold_on_expiry_disabled_adds_reason_without_panel_call(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_103,
        status=SubscriptionStatus.DISABLED,
    )
    await subscription_repository.add_switch_off(
        target.id, SwitchOffSource.EXPIRY, now=datetime_now()
    )
    panel = _Panel(remnawave_sdk, monkeypatch)

    held = await holds.place(OWNER, _hold(target.id))

    assert panel.calls == []
    assert held.status is SubscriptionStatus.DISABLED
    assert _sources(held) == [SwitchOffSource.ADMIN, SwitchOffSource.EXPIRY]
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add"]


async def test_place_hold_on_limited(
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_130,
        status=SubscriptionStatus.LIMITED,
    )

    held = await holds.place(OWNER, _hold(target.id))

    assert remnawave_store[7_130]["status"] == "DISABLED"
    assert held.status is SubscriptionStatus.DISABLED
    assert held.admin_hold is not None


@pytest.mark.parametrize("until", [timedelta(minutes=-1), timedelta(days=366)])
async def test_place_hold_refuses_until_in_past_or_beyond_a_year(
    until: timedelta,
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_104)

    with pytest.raises(ValidationError) as error:
        await holds.place(OWNER, _hold(target.id, until=until))

    assert error.value.code is ErrorCode.SUBSCRIPTION_HOLD_UNTIL_INVALID
    assert remnawave_store[7_104]["status"] == "ACTIVE"


async def test_place_hold_on_expired_in_grace(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_105,
        status=SubscriptionStatus.EXPIRED,
    )
    grace_until = truncate_to_ms(datetime_now() + timedelta(days=2))
    await session.execute(
        update(Subscription).where(Subscription.id == target.id).values(grace_until=grace_until)
    )

    held = await holds.place(OWNER, _hold(target.id))

    assert held.status is SubscriptionStatus.DISABLED
    assert held.admin_hold is not None
    assert held.grace_until == grace_until


async def test_place_hold_claim_before_panel(
    holds: _Holds,
    uow: UnitOfWork,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_106)
    disable_user = remnawave_sdk.users.disable_user
    seen: list[list[str]] = []

    async def checks_the_claim(*args: Any) -> Any:
        # the test session can't see another one's commits: no open transaction stands in
        assert uow._depth == 0
        rows = await session.scalars(
            select(SubscriptionSwitchOff.source).where(
                SubscriptionSwitchOff.subscription_id == target.id,
                SubscriptionSwitchOff.lifted_at.is_(None),
            )
        )
        seen.append(list(rows.all()))
        return await disable_user(*args)

    monkeypatch.setattr(remnawave_sdk.users, "disable_user", checks_the_claim)

    await holds.place(OWNER, _hold(target.id))

    assert seen == [["ADMIN"]]


async def test_place_hold_panel_refusal_abandons_claim(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_123)

    async def refused(*args: Any) -> Any:
        raise RuntimeError("panel down")

    monkeypatch.setattr(remnawave_sdk.users, "disable_user", refused)

    with pytest.raises(RuntimeError):
        await holds.place(OWNER, _hold(target.id))

    after = await subscription_repository.get_by_id(target.id)
    assert after.status is SubscriptionStatus.ACTIVE
    assert after.switch_offs == []
    lifted_by = await session.scalars(
        select(SubscriptionSwitchOff.lifted_by).where(
            SubscriptionSwitchOff.subscription_id == target.id
        )
    )
    assert lifted_by.all() == ["SUPERSEDED"]
    # the customer is never told of a pause the panel refused
    assert await _hold_events(session, target.id) == []


async def test_place_hold_failure_leaves_panel_off_for_a_row_deleted_meanwhile(
    holds: _Holds,
    uow: UnitOfWork,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_109)
    panel = _Panel(remnawave_sdk, monkeypatch)

    async def deleted_meanwhile(*args: Any) -> None:
        async with uow:
            await subscription_repository.mark_deleted(target.id)

    monkeypatch.setattr(place_subscription_hold, "drop_connections", deleted_meanwhile)

    with pytest.raises(ValidationError) as error:
        await holds.place(OWNER, _hold(target.id))

    assert error.value.code is ErrorCode.SUBSCRIPTION_DELETED
    assert panel.calls == ["disable_user"]
    assert remnawave_store[7_109]["status"] == "DISABLED"


async def test_stale_enabled_webhook_keeps_hold(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
    redis: Redis,
) -> None:
    transport, _, _ = make_fake_remnawave_transport(remnawave_store)
    sdk = RemnawaveSDK(
        client=httpx.AsyncClient(
            transport=PanelWriteRecorder(transport, redis), base_url="http://fake-panel.test/api"
        )
    )
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_107)
    # built by the panel before the hold's switch-off, delivered after it
    stale = user_event_payload(event="user.enabled", remnawave_user_id=7_107, status="ACTIVE")
    stale["data"]["expireAt"] = target.expire_at.isoformat()
    await _holds(session, sdk, uow, event_publisher).place(OWNER, _hold(target.id))

    subscriptions = SubscriptionRepository(session)
    users = UserRepository(session)
    settings = SettingsRepository(session)
    lifecycle = SubscriptionLifecycleService(subscriptions, CreditSegmentRepository(session))
    sync = SyncSubscriptionStatusUseCase(
        subscriptions, uow, event_publisher, lifecycle, sdk, settings
    )
    enter = EnterGraceUseCase(
        subscriptions,
        PlanRepository(session),
        settings,
        users,
        lifecycle,
        sdk,
        uow,
        event_publisher,
        sync,
    )
    end = EndGraceUseCase(subscriptions, users, settings, sdk, uow, event_publisher)
    publish = PublishPanelEventUseCase(subscriptions, users, uow, event_publisher, redis)
    webhook = ProcessRemnawaveWebhookUseCase(
        sync, publish, enter, end, subscriptions, settings, uow, redis
    )
    await webhook.system(ProcessRemnawaveWebhookDto(body=json.dumps(stale)))

    after = await subscription_repository.get_by_id(target.id)
    assert after.status is SubscriptionStatus.DISABLED
    assert after.admin_hold is not None


@pytest.mark.parametrize("held", [False, True])
async def test_disable_route_places_silent_indefinite_hold(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
    held: bool,
) -> None:
    target = await _on_panel(
        subscription_repository, user_repository, remnawave_store, 7_120 + int(held)
    )
    if held:
        await holds.place(OWNER, _hold(target.id))
    panel = _Panel(remnawave_sdk, monkeypatch)

    disabled = await holds.set_enabled(
        OWNER, SetSubscriptionEnabledDto(subscription_id=target.id, enabled=False)
    )

    # already off for the first hold: only its terms change
    assert panel.calls == ([] if held else ["disable_user"])
    assert remnawave_store[7_120 + int(held)]["status"] == "DISABLED"
    assert disabled.status is SubscriptionStatus.DISABLED
    [hold] = disabled.switch_offs
    assert (hold.source, hold.until, hold.reason, hold.notify_customer) == (
        SwitchOffSource.ADMIN,
        None,
        HoldReason.OTHER,
        False,
    )
    events = await _hold_events(session, target.id)
    assert events[-1]["action"] == ("update" if held else "add")
    assert events[-1]["notify_customer"] is False


async def test_place_hold_keeps_exactly_one_reason(
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_122)

    held = await holds.place(OWNER, _hold(target.id))

    assert held.status is SubscriptionStatus.DISABLED
    assert [off.source for off in held.switch_offs] == [SwitchOffSource.ADMIN]


async def test_admin_lift_turns_on_and_clears(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_111)
    await holds.place(OWNER, _hold(target.id))
    panel = _Panel(remnawave_sdk, monkeypatch)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert panel.calls == ["enable_user"]
    assert remnawave_store[7_111]["status"] == "ACTIVE"
    assert lifted.status is SubscriptionStatus.ACTIVE
    assert lifted.admin_hold is None
    events = await _hold_events(session, target.id)
    assert [e["action"] for e in events] == ["add", "lift"]
    assert events[1]["restored"] is True
    assert events[1]["expired"] is False
    assert events[1]["reason"] == "TORRENT"


async def test_lift_after_expiry_records_it(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_131)
    await holds.place(OWNER, _hold(target.id))
    await session.execute(
        update(Subscription)
        .where(Subscription.id == target.id)
        .values(expire_at=datetime_now() - timedelta(days=1))
    )

    await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    events = await _hold_events(session, target.id)
    assert [e["expired"] for e in events] == [False, True]


async def test_lift_not_held_is_noop(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_112)
    panel = _Panel(remnawave_sdk, monkeypatch)

    result = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert panel.calls == []
    assert result.status is SubscriptionStatus.ACTIVE
    assert await _hold_events(session, target.id) == []


async def test_timer_lift_skips_hold_not_due(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_113)
    await holds.place(OWNER, _hold(target.id))
    panel = _Panel(remnawave_sdk, monkeypatch)

    result = await holds.lift.system(
        LiftSubscriptionHoldDto(subscription_id=target.id, by_timer=True)
    )

    assert panel.calls == []
    assert result.admin_hold is not None
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add"]


async def _due(holds: _Holds, session: AsyncSession, subscription_id: int) -> None:
    await holds.place(OWNER, _hold(subscription_id))
    await session.execute(
        update(SubscriptionSwitchOff)
        .where(
            SubscriptionSwitchOff.subscription_id == subscription_id,
            SubscriptionSwitchOff.lifted_at.is_(None),
        )
        .values(until=datetime_now() - timedelta(minutes=1))
    )


async def test_timer_lift_keeps_a_hold_extended_meanwhile(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_114)
    await _due(holds, session, target.id)
    panel = _Panel(remnawave_sdk, monkeypatch)
    turned_on = remnawave_sdk.users.enable_user
    extended = _hold(target.id, until=timedelta(days=1))

    async def extended_meanwhile(*args: Any) -> Any:
        answer = await turned_on(*args)
        await holds.place(OWNER, extended)
        return answer

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", extended_meanwhile)

    result = await holds.lift.system(
        LiftSubscriptionHoldDto(subscription_id=target.id, by_timer=True)
    )

    assert panel.calls == ["enable_user", "disable_user"]
    assert remnawave_store[7_114]["status"] == "DISABLED"
    assert remnawave_store[7_114]["droppedConnections"] == 2
    assert result.status is SubscriptionStatus.DISABLED
    assert result.admin_hold is not None
    assert admin_hold(result).until == extended.until
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add", "update"]


async def test_double_lift_publishes_once(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_128)
    await _due(holds, session, target.id)
    switch_offs = holds.lift._switch_offs
    release = switch_offs.release

    async def timer_first(*args: Any, **kwargs: Any) -> Any:
        monkeypatch.setattr(switch_offs, "release", release)
        await holds.lift.system(LiftSubscriptionHoldDto(subscription_id=target.id, by_timer=True))
        return await release(*args, **kwargs)

    monkeypatch.setattr(switch_offs, "release", timer_first)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert lifted.status is SubscriptionStatus.ACTIVE
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add", "lift"]


async def test_double_lift_racing_through_the_panel_keeps_it_on(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_132)
    await _due(holds, session, target.id)
    panel = _Panel(remnawave_sdk, monkeypatch)
    enable_user = remnawave_sdk.users.enable_user

    async def timer_lifts_meanwhile(*args: Any) -> Any:
        # the admin's release is past its first transaction: the timer runs a whole one
        monkeypatch.setattr(remnawave_sdk.users, "enable_user", enable_user)
        await holds.lift.system(LiftSubscriptionHoldDto(subscription_id=target.id, by_timer=True))
        return await enable_user(*args)

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", timer_lifts_meanwhile)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert "disable_user" not in panel.calls
    assert remnawave_store[7_132]["status"] == "ACTIVE"
    assert lifted.status is SubscriptionStatus.ACTIVE
    assert (await subscription_repository.get_by_id(target.id)).status is (
        SubscriptionStatus.ACTIVE
    )
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add", "lift"]


async def test_lift_records_itself_when_its_own_echo_lifted_first(
    holds: _Holds,
    uow: UnitOfWork,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_136)
    await holds.place(OWNER, _hold(target.id))
    enable_user = remnawave_sdk.users.enable_user

    async def echo_synced_first(*args: Any) -> Any:
        enabled = await enable_user(*args)
        # the user.enabled webhook beats the lift's second transaction
        async with uow:
            await holds.lifecycle.sync_status(target.id, SubscriptionStatus.ACTIVE)
        return enabled

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", echo_synced_first)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert lifted.status is SubscriptionStatus.ACTIVE
    events = await _hold_events(session, target.id)
    assert [e["action"] for e in events] == ["add", "lift"]
    assert (events[1]["lifted_by"], events[1]["restored"]) == ("ADMIN", True)
    lifted_by = await session.scalars(
        select(SubscriptionSwitchOff.lifted_by).where(
            SubscriptionSwitchOff.subscription_id == target.id
        )
    )
    assert lifted_by.all() == ["ADMIN"]


async def test_lift_switches_back_off_a_row_that_replaced_it_with_the_hold(
    holds: _Holds,
    uow: UnitOfWork,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_137)
    held = await holds.place(OWNER, _hold(target.id))
    enable_user = remnawave_sdk.users.enable_user
    successors: list[SubscriptionDto] = []

    async def changed_meanwhile(*args: Any) -> Any:
        # a plan change between the lift's two transactions carries the hold onto a new row
        async with uow:
            await subscription_repository.mark_deleted(target.id)
            successor = await subscription_repository.create(
                CreateSubscriptionDto(
                    user_id=target.user_id,
                    remnawave_user_id=7_137,
                    status=SubscriptionStatus.DISABLED,
                    traffic_limit=100,
                    device_limit=3,
                    expire_at=target.expire_at,
                    url=target.url,
                    plan_snapshot=make_plan_snapshot(),
                )
            )
            successors.append(await carry_switch_offs(subscription_repository, held, successor))
        return await enable_user(*args)

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", changed_meanwhile)

    with pytest.raises(ValidationError) as refused:
        await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    # the admin learns the pause still holds, on the new row
    assert refused.value.code is ErrorCode.SUBSCRIPTION_DELETED
    assert remnawave_store[7_137]["status"] == "DISABLED"
    [successor] = successors
    assert (await subscription_repository.get_by_id(successor.id)).admin_hold is not None


async def test_timer_leaves_a_hold_extended_before_the_lock(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_129)
    await _due(holds, session, target.id)
    switch_offs = holds.lift._switch_offs
    release = switch_offs.release
    extended = _hold(target.id, until=timedelta(days=1))

    async def extended_first(*args: Any, **kwargs: Any) -> Any:
        await holds.place(OWNER, extended)
        return await release(*args, **kwargs)

    monkeypatch.setattr(switch_offs, "release", extended_first)
    panel = _Panel(remnawave_sdk, monkeypatch)

    kept = await holds.lift.system(
        LiftSubscriptionHoldDto(subscription_id=target.id, by_timer=True)
    )

    assert panel.calls == []
    assert kept.status is SubscriptionStatus.DISABLED
    assert admin_hold(kept).until == extended.until
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add", "update"]


async def test_lift_for_blocked_customer_turns_on_without_a_blacklist_reason(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    # a block alone never switches access off; the blacklist does, through its own reason
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_115)
    await holds.place(OWNER, _hold(target.id))
    await user_repository.set_blocked(target.user_id, True)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert remnawave_store[7_115]["status"] == "ACTIVE"
    assert lifted.status is SubscriptionStatus.ACTIVE
    assert lifted.switch_offs == []
    events = await _hold_events(session, target.id)
    assert [e["action"] for e in events] == ["add", "lift"]
    assert events[1]["restored"] is True


async def test_lift_for_blacklisted_customer_keeps_the_blacklist_reason(
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_135)
    await holds.place(OWNER, _hold(target.id))
    await subscription_repository.add_switch_off(
        target.id, SwitchOffSource.BLACKLIST, now=datetime_now()
    )
    await user_repository.set_blocked(target.user_id, True)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert remnawave_store[7_135]["status"] == "DISABLED"
    assert lifted.status is SubscriptionStatus.DISABLED
    assert _sources(lifted) == [SwitchOffSource.BLACKLIST]


async def test_lift_hold_keeps_panel_off_while_expiry_remains(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_124,
        status=SubscriptionStatus.DISABLED,
    )
    await subscription_repository.add_switch_off(
        target.id, SwitchOffSource.EXPIRY, now=datetime_now()
    )
    await holds.place(OWNER, _hold(target.id))
    panel = _Panel(remnawave_sdk, monkeypatch)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert panel.calls == []
    assert remnawave_store[7_124]["status"] == "DISABLED"
    assert lifted.status is SubscriptionStatus.DISABLED
    assert _sources(lifted) == [SwitchOffSource.EXPIRY]
    events = await _hold_events(session, target.id)
    assert [e["action"] for e in events] == ["add", "lift"]
    assert events[1]["restored"] is False


async def test_enable_lifts_every_reason(
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_125,
        status=SubscriptionStatus.DISABLED,
    )
    now = datetime_now()
    await subscription_repository.add_switch_off(target.id, SwitchOffSource.EXPIRY, now=now)
    await subscription_repository.add_switch_off(target.id, SwitchOffSource.PANEL, now=now)
    await holds.place(OWNER, _hold(target.id))

    enabled = await holds.set_enabled(
        OWNER, SetSubscriptionEnabledDto(subscription_id=target.id, enabled=True)
    )

    assert remnawave_store[7_125]["status"] == "ACTIVE"
    assert enabled.status is SubscriptionStatus.ACTIVE
    assert enabled.switch_offs == []
    assert enabled.expiry_disable_handled_at is not None


async def test_enable_tells_the_customer_their_pause_ended(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_133)
    await holds.place(OWNER, _hold(target.id))

    await holds.set_enabled(
        OWNER, SetSubscriptionEnabledDto(subscription_id=target.id, enabled=True)
    )

    events = await _hold_events(session, target.id)
    assert [e["action"] for e in events] == ["add", "lift"]
    lift = events[1]
    assert (lift["source"], lift["lifted_by"], lift["reason"], lift["notify_customer"]) == (
        "ADMIN",
        "ADMIN",
        "TORRENT",
        True,
    )
    assert lift["restored"] is True


async def test_enable_turns_on_a_disabled_row_without_reasons(
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_126,
        status=SubscriptionStatus.DISABLED,
    )

    enabled = await holds.set_enabled(
        OWNER, SetSubscriptionEnabledDto(subscription_id=target.id, enabled=True)
    )

    assert remnawave_store[7_126]["status"] == "ACTIVE"
    assert enabled.status is SubscriptionStatus.ACTIVE
    assert enabled.expiry_disable_handled_at is None


async def test_enable_for_blocked_customer_turns_on(
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_127)
    await holds.place(OWNER, _hold(target.id))
    await user_repository.set_blocked(target.user_id, True)

    enabled = await holds.set_enabled(
        OWNER, SetSubscriptionEnabledDto(subscription_id=target.id, enabled=True)
    )

    assert remnawave_store[7_127]["status"] == "ACTIVE"
    assert enabled.status is SubscriptionStatus.ACTIVE
    assert enabled.switch_offs == []


async def test_lift_in_grace_restores_grace_config(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_116,
        status=SubscriptionStatus.EXPIRED,
    )
    await session.execute(
        update(Subscription)
        .where(Subscription.id == target.id)
        .values(grace_until=truncate_to_ms(datetime_now() + timedelta(days=2)))
    )
    await holds.place(OWNER, _hold(target.id))
    panel = _Panel(remnawave_sdk, monkeypatch)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert panel.calls == ["update_user"]
    assert lifted.status is SubscriptionStatus.EXPIRED
    assert lifted.admin_hold is None


async def test_lift_panel_failure_keeps_hold(
    holds: _Holds,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_117)
    await holds.place(OWNER, _hold(target.id))

    async def broken(*args: Any) -> Any:
        raise RuntimeError("panel down")

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", broken)

    with pytest.raises(RuntimeError):
        await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    after = await subscription_repository.get_by_id(target.id)
    assert after.admin_hold is not None
    assert after.status is SubscriptionStatus.DISABLED


async def test_sweep_lifts_due_and_survives_one_failure(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_118)
    second = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_119)
    await _due(holds, session, first.id)
    await _due(holds, session, second.id)
    turned_on = remnawave_sdk.users.enable_user

    async def fails_first(user_id: int) -> Any:
        if user_id == 7_118:
            raise RuntimeError("panel down")
        return await turned_on(user_id)

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", fails_first)

    await holds.sweep.system()

    assert (await subscription_repository.get_by_id(first.id)).admin_hold is not None
    lifted = await subscription_repository.get_by_id(second.id)
    assert lifted.admin_hold is None
    assert lifted.status is SubscriptionStatus.ACTIVE


async def test_sweep_moves_past_a_full_batch_of_failing_holds(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failing = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_138)
    behind = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_139)
    # the failing hold ends first, so it heads every batch
    await _due(holds, session, failing.id)
    await _due(holds, session, behind.id)
    monkeypatch.setattr(sweep_subscription_holds, "_BATCH", 1)
    turned_on = remnawave_sdk.users.enable_user

    async def panel_user_gone(user_id: int) -> Any:
        if user_id == 7_138:
            raise RuntimeError("panel user not found")
        return await turned_on(user_id)

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", panel_user_gone)

    await holds.sweep.system()

    assert (await subscription_repository.get_by_id(failing.id)).admin_hold is not None
    assert (await subscription_repository.get_by_id(behind.id)).admin_hold is None


async def test_renew_held_adds_days_and_stays_disabled(
    session: AsyncSession,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = await plan_repository.create(
        CreatePlanDto(
            public_code="holdrenew",
            name="holdrenew",
            type=PlanType.BOTH,
            traffic_limit=100,
            device_limit=3,
        )
    )
    expire_at = truncate_to_ms(datetime_now() + timedelta(days=5))
    target = await create_subscription(
        subscription_repository,
        user_repository,
        telegram_id=7_201,
        remnawave_user_id=7_201,
        status=SubscriptionStatus.DISABLED,
        expire_at=expire_at,
        plan_id=plan.id,
    )
    payload = _user_payload(user_id=7_201, username="rs_7201", expire_at=expire_at)
    payload["status"] = "DISABLED"
    remnawave_store[7_201] = payload
    held = await subscription_repository.add_switch_off(
        target.id,
        SwitchOffSource.ADMIN,
        now=datetime_now(),
        until=datetime_now() + timedelta(days=2),
        reason=HoldReason.TORRENT,
        comment=None,
    )
    panel = _Panel(remnawave_sdk, monkeypatch)
    lifecycle = SubscriptionLifecycleService(
        subscription_repository, CreditSegmentRepository(session)
    )
    purchase = PurchaseSubscriptionUseCase(
        subscription_repository,
        make_eligibility(session),
        remnawave_sdk,
        uow,
        event_publisher,
        lifecycle,
        PricingRepository(session),
        PurchaseIdempotencyRepository(session),
        user_repository,
        AppConfig.get(),
        SettingsRepository(session),
        recurring_closer=make_recurring_lifecycle(session),
    )
    buyer = await user_repository.find_by_id(held.user_id)
    assert buyer is not None

    renewed = await purchase(
        buyer,
        PurchaseSubscriptionDto(
            user_id=held.user_id,
            plan_snapshot=snapshot_from_plan(plan, price_paid=Decimal("299.00"), duration_days=30),
            duration_days=30,
            price_paid=Decimal("299.00"),
            currency=Currency.RUB,
            purchase_type=PurchaseType.RENEW,
            target_subscription_id=held.id,
            idempotency_key=uuid4().hex,
            refuse_disabled_target=True,
        ),
    )

    assert renewed.expire_at > expire_at
    assert renewed.status is SubscriptionStatus.DISABLED
    assert renewed.admin_hold is not None
    assert remnawave_store[7_201]["status"] == "DISABLED"
    assert "enable_user" not in panel.calls


@pytest.mark.parametrize("panel_status", ["DISABLED", "ACTIVE"])
async def test_change_fulfilled_after_hold_carries_it_only_onto_disabled_row(
    panel_status: str,
    session: AsyncSession,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = await plan_repository.create(
        CreatePlanDto(
            public_code="holdchange",
            name="holdchange",
            type=PlanType.BOTH,
            traffic_limit=100,
            device_limit=3,
        )
    )
    expire_at = truncate_to_ms(datetime_now() + timedelta(days=5))
    target = await create_subscription(
        subscription_repository,
        user_repository,
        telegram_id=7_202,
        remnawave_user_id=7_202,
        status=SubscriptionStatus.DISABLED,
        expire_at=expire_at,
    )
    payload = _user_payload(user_id=7_202, username="rs_7202", expire_at=expire_at)
    # ACTIVE: the change switched the panel user on, as for an expired row
    payload["status"] = panel_status
    remnawave_store[7_202] = payload
    # placed after checkout, before the paid order is fulfilled
    held = await subscription_repository.add_switch_off(
        target.id,
        SwitchOffSource.ADMIN,
        now=truncate_to_ms(datetime_now() - timedelta(hours=1)),
        until=truncate_to_ms(datetime_now() + timedelta(hours=2)),
        reason=HoldReason.TORRENT,
        comment="torrent seen",
    )
    panel = _Panel(remnawave_sdk, monkeypatch)
    lifecycle = SubscriptionLifecycleService(
        subscription_repository, CreditSegmentRepository(session)
    )
    purchase = PurchaseSubscriptionUseCase(
        subscription_repository,
        make_eligibility(session),
        remnawave_sdk,
        uow,
        event_publisher,
        lifecycle,
        PricingRepository(session),
        PurchaseIdempotencyRepository(session),
        user_repository,
        AppConfig.get(),
        SettingsRepository(session),
        recurring_closer=make_recurring_lifecycle(session),
    )
    buyer = await user_repository.find_by_id(held.user_id)
    assert buyer is not None

    changed = await purchase(
        buyer,
        PurchaseSubscriptionDto(
            user_id=held.user_id,
            plan_snapshot=snapshot_from_plan(plan, price_paid=Decimal("299.00"), duration_days=30),
            duration_days=30,
            price_paid=Decimal("299.00"),
            currency=Currency.RUB,
            purchase_type=PurchaseType.CHANGE,
            target_subscription_id=held.id,
            idempotency_key=uuid4().hex,
        ),
    )

    assert changed.id != held.id
    assert admin_hold(held).until is not None
    due = await subscription_repository.list_due_admin_holds(admin_hold(held).until, 10)
    if panel_status == "ACTIVE":
        assert changed.status is SubscriptionStatus.ACTIVE
        assert changed.admin_hold is None
        assert due == []
        return
    assert changed.status is SubscriptionStatus.DISABLED
    assert admin_hold(changed).created_at == admin_hold(held).created_at
    assert admin_hold(changed).until == admin_hold(held).until
    assert admin_hold(changed).reason is HoldReason.TORRENT
    assert admin_hold(changed).comment == "torrent seen"
    assert remnawave_store[7_202]["status"] == "DISABLED"
    assert "enable_user" not in panel.calls
    assert [s.id for s in due] == [changed.id]


async def test_lift_in_grace_is_not_reported_as_expired(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(
        subscription_repository,
        user_repository,
        remnawave_store,
        7_132,
        status=SubscriptionStatus.EXPIRED,
    )
    await session.execute(
        update(Subscription)
        .where(Subscription.id == target.id)
        .values(
            expire_at=datetime_now() - timedelta(days=1),
            grace_until=truncate_to_ms(datetime_now() + timedelta(days=2)),
        )
    )
    await holds.place(OWNER, _hold(target.id))

    await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    events = await _hold_events(session, target.id)
    assert [e["expired"] for e in events] == [False, False]


async def _paused_days_ago(
    holds: _Holds, session: AsyncSession, subscription_id: int, days: int, **expire: Any
) -> None:
    """A hold that gives its time back, placed `days` ago; `expire` sets the row's expiry."""
    await holds.place(
        OWNER,
        PlaceSubscriptionHoldDto(
            subscription_id=subscription_id,
            until=None,
            reason=HoldReason.PAYMENT_REVIEW,
            comment=None,
            return_days=True,
        ),
    )
    await session.execute(
        update(SubscriptionSwitchOff)
        .where(SubscriptionSwitchOff.subscription_id == subscription_id)
        .values(created_at=datetime_now() - timedelta(days=days))
    )
    if expire:
        await session.execute(
            update(Subscription).where(Subscription.id == subscription_id).values(**expire)
        )


def _near(actual: Any, expected: Any) -> bool:
    return abs(actual - expected) < timedelta(minutes=1)


async def test_lift_gives_the_paused_time_back(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_141)
    await _paused_days_ago(holds, session, target.id, 3)
    panel = _Panel(remnawave_sdk, monkeypatch)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    expected = target.expire_at + timedelta(days=3)
    assert panel.calls == ["update_user"]
    assert lifted.status is SubscriptionStatus.ACTIVE
    assert _near(lifted.expire_at, expected)
    assert remnawave_store[7_141]["status"] == "ACTIVE"
    assert _near(datetime.fromisoformat(remnawave_store[7_141]["expireAt"]), expected)
    assert lifted.panel_restore_due_at is None
    events = await _hold_events(session, target.id)
    assert events[-1]["extended_until"] is not None
    assert events[-1]["return_days"] is True


async def test_lift_without_return_days_keeps_the_expiry(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_142)
    await holds.place(OWNER, _hold(target.id))

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert lifted.expire_at == target.expire_at
    events = await _hold_events(session, target.id)
    assert events[-1]["extended_until"] is None


async def test_lift_revives_a_term_that_ran_out_while_paused(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_143)
    ran_out = datetime_now() - timedelta(days=1)
    await _paused_days_ago(holds, session, target.id, 3, expire_at=ran_out)
    await subscription_repository.add_switch_off(
        target.id, SwitchOffSource.EXPIRY, now=datetime_now()
    )

    lifted = await holds.set_enabled(
        OWNER, SetSubscriptionEnabledDto(subscription_id=target.id, enabled=True)
    )

    # two days were left when it was paused: two days from now
    assert _near(lifted.expire_at, datetime_now() + timedelta(days=2))
    assert lifted.switch_offs == []
    assert lifted.status is SubscriptionStatus.ACTIVE
    assert remnawave_store[7_143]["status"] == "ACTIVE"


@pytest.mark.parametrize(
    "expire_at",
    [
        pytest.param(timedelta(days=-5), id="over-before-the-pause"),
        pytest.param(None, id="unlimited"),
    ],
)
async def test_lift_gives_nothing_back_when_nothing_was_lost(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
    expire_at: Optional[timedelta],
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_144)
    expiry = (
        datetime_now() + expire_at if expire_at is not None else datetime_now().replace(year=2099)
    )
    await _paused_days_ago(holds, session, target.id, 3, expire_at=truncate_to_ms(expiry))

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert lifted.expire_at == truncate_to_ms(expiry)


async def test_lift_with_another_reason_moves_the_expiry_and_queues_the_push(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_145)
    await _paused_days_ago(holds, session, target.id, 2)
    await subscription_repository.add_switch_off(
        target.id, SwitchOffSource.BLACKLIST, now=datetime_now()
    )
    panel = _Panel(remnawave_sdk, monkeypatch)

    lifted = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert panel.calls == []
    assert lifted.status is SubscriptionStatus.DISABLED
    assert _sources(lifted) == [SwitchOffSource.BLACKLIST]
    assert _near(lifted.expire_at, target.expire_at + timedelta(days=2))
    assert lifted.panel_restore_due_at is not None


async def test_lift_panel_refusal_gives_nothing_back(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_146)
    await _paused_days_ago(holds, session, target.id, 3)

    async def broken(*args: Any) -> Any:
        raise RuntimeError("panel down")

    monkeypatch.setattr(remnawave_sdk.users, "update_user", broken)

    with pytest.raises(RuntimeError):
        await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    after = await subscription_repository.get_by_id(target.id)
    assert after.admin_hold is not None
    assert after.expire_at == target.expire_at


async def test_switched_on_in_the_panel_gives_the_paused_time_back(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
    remnawave_sdk: RemnawaveSDK,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_147)
    holds = _holds(session, remnawave_sdk, uow, event_publisher)
    await _paused_days_ago(holds, session, target.id, 4)
    subscriptions = SubscriptionRepository(session)
    lifecycle = SubscriptionLifecycleService(subscriptions, CreditSegmentRepository(session))
    sync = SyncSubscriptionStatusUseCase(
        subscriptions, uow, event_publisher, lifecycle, remnawave_sdk, SettingsRepository(session)
    )
    # the panel switched it on itself, with the expiry it had
    await sync.system(
        SyncSubscriptionStatusDto(
            remnawave_user_id=7_147,
            status=SubscriptionStatus.ACTIVE,
            source="webhook",
            expire_at=target.expire_at,
        )
    )

    after = await subscription_repository.get_by_id(target.id)
    assert after.status is SubscriptionStatus.ACTIVE
    assert after.admin_hold is None
    assert _near(after.expire_at, target.expire_at + timedelta(days=4))
    assert after.panel_restore_due_at is not None


async def test_lift_keeps_the_expiry_reason_when_the_pause_changed_meanwhile(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_149)
    ran_out = datetime_now() - timedelta(days=1)
    await _paused_days_ago(holds, session, target.id, 3, expire_at=ran_out)
    await subscription_repository.add_switch_off(
        target.id, SwitchOffSource.EXPIRY, now=datetime_now()
    )
    turned_on = remnawave_sdk.users.update_user
    changed = _hold(target.id, until=timedelta(days=1))

    async def changed_meanwhile(*args: Any) -> Any:
        answer = await turned_on(*args)
        monkeypatch.setattr(remnawave_sdk.users, "update_user", turned_on)
        await holds.place(OWNER, changed)
        return answer

    monkeypatch.setattr(remnawave_sdk.users, "update_user", changed_meanwhile)

    result = await holds.lift(OWNER, LiftSubscriptionHoldDto(subscription_id=target.id))

    assert truncate_to_ms(result.expire_at) == truncate_to_ms(ran_out)
    assert {off.source for off in result.switch_offs} == {
        SwitchOffSource.ADMIN,
        SwitchOffSource.EXPIRY,
    }
    assert result.status is SubscriptionStatus.DISABLED


async def test_new_terms_of_a_pause_are_recorded_when_the_panel_call_fails(
    holds: _Holds,
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _on_panel(subscription_repository, user_repository, remnawave_store, 7_150)
    await holds.place(OWNER, _hold(target.id))
    # an echo of a switch-on still in flight left the row live
    await session.execute(
        update(Subscription)
        .where(Subscription.id == target.id)
        .values(status=SubscriptionStatus.ACTIVE)
    )

    async def broken(*args: Any) -> Any:
        raise RuntimeError("panel down")

    monkeypatch.setattr(remnawave_sdk.users, "disable_user", broken)

    with pytest.raises(RuntimeError):
        await holds.place(OWNER, _hold(target.id, until=timedelta(days=2)))

    after = await subscription_repository.get_by_id(target.id)
    assert after.admin_hold is not None and after.admin_hold.until is not None
    assert [e["action"] for e in await _hold_events(session, target.id)] == ["add", "update"]

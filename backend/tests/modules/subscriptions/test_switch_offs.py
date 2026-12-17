import importlib
from datetime import timedelta
from decimal import Decimal
from itertools import count
from types import ModuleType
from typing import Any, Final, Iterator, Optional

import pytest
from remnapy import RemnawaveSDK
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.filters import expired_subscription
from app.core.db.models.subscription import Subscription
from app.core.db.models.subscription_switch_off import SubscriptionSwitchOff
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.utils.time import datetime_now
from app.modules.settings import SettingsRepository
from app.modules.subscriptions.credit_segment_repository import CreditSegmentRepository
from app.modules.subscriptions.dto import HoldReason, SubscriptionDto, SwitchOffDto
from app.modules.subscriptions.events import SwitchOffLiftedBy, SwitchOffSource
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.switch_offs import SwitchOffService
from app.modules.users.repository import UserRepository
from tests.fakes.remnawave import FakeUserStore, _user_payload
from tests.modules.subscriptions.factories import admin_hold, create_subscription

_MIGRATION: Final[ModuleType] = importlib.import_module(
    "app.core.db.migrations.versions.1075_subscription_switch_offs"
)
_ids: Iterator[int] = count(930_000)


async def _subscription(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    status: SubscriptionStatus = SubscriptionStatus.DISABLED,
) -> SubscriptionDto:
    n = next(_ids)
    return await create_subscription(
        subscription_repository,
        user_repository,
        telegram_id=n,
        remnawave_user_id=n,
        status=status,
    )


def _off(source: SwitchOffSource, *, until: bool = False) -> SwitchOffDto:
    now = datetime_now()
    admin = source is SwitchOffSource.ADMIN
    return SwitchOffDto(
        id=1,
        subscription_id=1,
        source=source,
        until=now + timedelta(days=1) if until else None,
        reason=HoldReason.OTHER if admin else None,
        comment=None,
        notify_customer=True,
        actor_id=None,
        created_at=now,
    )


async def test_add_and_lift_switch_off_round_trip(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    now = datetime_now()
    until = now + timedelta(days=3)

    held = await subscription_repository.add_switch_off(
        subscription.id,
        SwitchOffSource.ADMIN,
        now=now,
        until=until,
        reason=HoldReason.TORRENT,
        comment="seeding",
    )

    [off] = held.switch_offs
    assert (off.source, off.until, off.reason, off.comment) == (
        SwitchOffSource.ADMIN,
        until,
        HoldReason.TORRENT,
        "seeding",
    )
    assert off.created_at == now

    lifted = await subscription_repository.lift_switch_off(
        subscription.id, SwitchOffSource.ADMIN, lifted_by=SwitchOffLiftedBy.ADMIN, now=now
    )

    assert lifted.switch_offs == []
    assert (await subscription_repository.get_by_id(subscription.id)).switch_offs == []
    row = (
        await session.scalars(
            select(SubscriptionSwitchOff).where(
                SubscriptionSwitchOff.subscription_id == subscription.id
            )
        )
    ).one()
    assert (row.lifted_at, row.lifted_by) == (now, SwitchOffLiftedBy.ADMIN.value)


async def test_lift_without_an_active_switch_off_is_a_no_op(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)

    lifted = await subscription_repository.lift_switch_off(
        subscription.id,
        SwitchOffSource.CHANNEL,
        lifted_by=SwitchOffLiftedBy.CHANNEL,
        now=datetime_now(),
    )

    assert lifted.switch_offs == []


async def test_add_same_source_replaces_terms(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    first_at = datetime_now() - timedelta(hours=1)
    await subscription_repository.add_switch_off(
        subscription.id, SwitchOffSource.ADMIN, now=first_at, reason=HoldReason.TORRENT
    )
    until = datetime_now() + timedelta(days=2)

    replaced = await subscription_repository.add_switch_off(
        subscription.id,
        SwitchOffSource.ADMIN,
        now=datetime_now(),
        until=until,
        reason=HoldReason.SHARING,
        notify_customer=False,
        actor_id=subscription.user_id,
    )

    [off] = replaced.switch_offs
    assert (off.until, off.reason, off.notify_customer, off.actor_id) == (
        until,
        HoldReason.SHARING,
        False,
        subscription.user_id,
    )
    assert off.created_at == first_at


async def test_two_sources_coexist(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    now = datetime_now()
    await subscription_repository.add_switch_off(subscription.id, SwitchOffSource.EXPIRY, now=now)
    both = await subscription_repository.add_switch_off(
        subscription.id, SwitchOffSource.ADMIN, now=now, reason=HoldReason.ABUSE
    )
    assert {off.source for off in both.switch_offs} == {
        SwitchOffSource.EXPIRY,
        SwitchOffSource.ADMIN,
    }

    left = await subscription_repository.lift_switch_off(
        subscription.id, SwitchOffSource.EXPIRY, lifted_by=SwitchOffLiftedBy.PAYMENT, now=now
    )

    assert [off.source for off in left.switch_offs] == [SwitchOffSource.ADMIN]
    assert left.admin_hold is not None
    assert left.switch_off(SwitchOffSource.EXPIRY) is None


async def test_lift_all_switch_offs(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    now = datetime_now()
    await subscription_repository.add_switch_off(subscription.id, SwitchOffSource.EXPIRY, now=now)
    await subscription_repository.add_switch_off(subscription.id, SwitchOffSource.CHANNEL, now=now)

    lifted = await subscription_repository.lift_all_switch_offs(
        subscription.id, lifted_by=SwitchOffLiftedBy.PANEL, now=now
    )

    assert lifted.switch_offs == []
    assert not lifted.is_switched_off


async def test_list_due_admin_holds(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    now = datetime_now()
    due = await _subscription(subscription_repository, user_repository)
    later = await _subscription(subscription_repository, user_repository)
    forever = await _subscription(subscription_repository, user_repository)
    await subscription_repository.add_switch_off(
        due.id, SwitchOffSource.ADMIN, now=now, until=now, reason=HoldReason.OTHER
    )
    await subscription_repository.add_switch_off(
        later.id,
        SwitchOffSource.ADMIN,
        now=now,
        until=now + timedelta(days=1),
        reason=HoldReason.OTHER,
    )
    await subscription_repository.add_switch_off(
        forever.id, SwitchOffSource.ADMIN, now=now, reason=HoldReason.OTHER
    )

    listed = await subscription_repository.list_due_admin_holds(now, 10)

    assert [s.id for s in listed] == [due.id]


@pytest.mark.parametrize(
    ("offs", "allowed"),
    [
        ([], False),
        ([_off(SwitchOffSource.EXPIRY)], True),
        ([_off(SwitchOffSource.ADMIN, until=True)], True),
        ([_off(SwitchOffSource.ADMIN)], False),
        ([_off(SwitchOffSource.BLACKLIST)], False),
        ([_off(SwitchOffSource.PANEL)], False),
        ([_off(SwitchOffSource.EXPIRY), _off(SwitchOffSource.ADMIN, until=True)], True),
        ([_off(SwitchOffSource.EXPIRY), _off(SwitchOffSource.PANEL)], False),
    ],
)
async def test_renewal_allowed_matrix(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    offs: list[SwitchOffDto],
    allowed: bool,
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    assert subscription.model_copy(update={"switch_offs": offs}).renewal_allowed is allowed


async def test_expired_filter_matches_customer_status(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
) -> None:
    now = datetime_now()
    combos: list[tuple[SwitchOffSource, ...]] = [
        (),
        (SwitchOffSource.EXPIRY,),
        (SwitchOffSource.ADMIN,),
        (SwitchOffSource.PANEL,),
        (SwitchOffSource.CHANNEL,),
        (SwitchOffSource.EXPIRY, SwitchOffSource.ADMIN),
        (SwitchOffSource.EXPIRY, SwitchOffSource.BLACKLIST),
    ]
    ids: list[int] = []
    for status in SubscriptionStatus:
        if status is SubscriptionStatus.DELETED:
            continue
        for sources in combos:
            row = await _subscription(subscription_repository, user_repository, status)
            for source in sources:
                admin = source is SwitchOffSource.ADMIN
                await subscription_repository.add_switch_off(
                    row.id, source, now=now, reason=HoldReason.OTHER if admin else None
                )
            ids.append(row.id)
    # an expired lifted row stays out of the filter's own judgement
    lifted = await _subscription(subscription_repository, user_repository)
    await subscription_repository.add_switch_off(lifted.id, SwitchOffSource.EXPIRY, now=now)
    await subscription_repository.lift_switch_off(
        lifted.id, SwitchOffSource.EXPIRY, lifted_by=SwitchOffLiftedBy.ADMIN, now=now
    )
    ids.append(lifted.id)

    filtered = set(
        await session.scalars(
            select(Subscription.id).where(Subscription.id.in_(ids), expired_subscription())
        )
    )
    expected = {
        sid
        for sid in ids
        if (await subscription_repository.get_by_id(sid)).customer_status
        is SubscriptionStatus.EXPIRED
    }
    assert filtered == expected
    assert expected  # the combinations cover both sides


async def test_compat_properties(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    expired_at = datetime_now() - timedelta(hours=2)
    until = datetime_now() + timedelta(days=1)
    plain = await subscription_repository.get_by_id(subscription.id)
    assert not plain.paused_by_channel_leave
    assert plain.expiry_disabled_at is None
    assert plain.admin_hold is None

    await subscription_repository.add_switch_off(
        subscription.id, SwitchOffSource.EXPIRY, now=expired_at
    )
    expired = await subscription_repository.get_by_id(subscription.id)
    assert expired.expiry_disabled_at == expired_at
    assert expired.disabled_by_expiry
    assert expired.customer_status is SubscriptionStatus.EXPIRED

    await subscription_repository.add_switch_off(
        subscription.id, SwitchOffSource.CHANNEL, now=datetime_now()
    )
    held_at = datetime_now()
    both = await subscription_repository.add_switch_off(
        subscription.id,
        SwitchOffSource.ADMIN,
        now=held_at,
        until=until,
        reason=HoldReason.SHARING,
        comment="note",
    )
    assert both.paused_by_channel_leave
    assert not both.disabled_by_expiry
    assert both.customer_status is SubscriptionStatus.DISABLED
    hold = admin_hold(both)
    assert (hold.created_at, hold.until, hold.reason, hold.comment) == (
        held_at,
        until,
        HoldReason.SHARING,
        "note",
    )


async def test_mark_deleted_lifts_every_reason(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    for source in (SwitchOffSource.EXPIRY, SwitchOffSource.CHANNEL, SwitchOffSource.BLACKLIST):
        await subscription_repository.add_switch_off(subscription.id, source, now=datetime_now())

    deleted = await subscription_repository.mark_deleted(subscription.id)

    assert deleted.switch_offs == []
    lifted_by = await session.scalars(
        select(SubscriptionSwitchOff.lifted_by).where(
            SubscriptionSwitchOff.subscription_id == subscription.id
        )
    )
    assert set(lifted_by.all()) == {"SUPERSEDED"}


async def test_check_constraint_reason_only_for_admin(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(
                SubscriptionSwitchOff(
                    subscription_id=subscription.id,
                    source=SwitchOffSource.EXPIRY.value,
                    reason=HoldReason.OTHER.value,
                )
            )
            await session.flush()

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(
                SubscriptionSwitchOff(
                    subscription_id=subscription.id, source=SwitchOffSource.ADMIN.value
                )
            )
            await session.flush()


async def test_migration_round_trip_keeps_disabled_rows(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
) -> None:
    by_rule = await _subscription(subscription_repository, user_repository)
    by_channel = await _subscription(subscription_repository, user_repository)
    bare = await _subscription(subscription_repository, user_repository)
    active = await _subscription(
        subscription_repository, user_repository, SubscriptionStatus.ACTIVE
    )
    deleted = await _subscription(
        subscription_repository, user_repository, SubscriptionStatus.DELETED
    )
    ruled_at = datetime_now() - timedelta(days=1)
    # the 1074 shape, rolled back with the test
    await session.execute(
        text(
            "ALTER TABLE subscriptions ADD COLUMN paused_by_channel_leave boolean "
            "NOT NULL DEFAULT false, ADD COLUMN expiry_disabled_at timestamptz"
        )
    )
    await session.execute(
        text("UPDATE subscriptions SET expiry_disabled_at = :at WHERE id = ANY(:ids)"),
        {"at": ruled_at, "ids": [by_rule.id, deleted.id]},
    )
    await session.execute(
        text("UPDATE subscriptions SET paused_by_channel_leave = true WHERE id = :id"),
        {"id": by_channel.id},
    )
    mine = (by_rule.id, by_channel.id, bare.id, active.id, deleted.id)

    for statement in _MIGRATION._MOVE_IN:
        await session.execute(text(statement))

    moved = await session.execute(
        select(
            SubscriptionSwitchOff.subscription_id,
            SubscriptionSwitchOff.source,
            SubscriptionSwitchOff.created_at,
        ).where(SubscriptionSwitchOff.subscription_id.in_(mine))
    )
    by_id = {sid: (source, at) for sid, source, at in moved.tuples()}
    assert by_id[by_rule.id] == ("EXPIRY", ruled_at)
    assert by_id[by_channel.id][0] == "CHANNEL"
    assert by_id[bare.id][0] == "PANEL"
    assert active.id not in by_id
    assert deleted.id not in by_id

    for statement in _MIGRATION._MOVE_OUT:
        await session.execute(text(statement))

    flags = await session.execute(
        text(
            "SELECT id, paused_by_channel_leave, expiry_disabled_at FROM subscriptions "
            "WHERE id = ANY(:ids)"
        ),
        {"ids": list(mine)},
    )
    back: dict[int, tuple[bool, Optional[object]]] = {
        sid: (paused, at) for sid, paused, at in flags.tuples()
    }
    assert back == {
        by_rule.id: (False, ruled_at),
        by_channel.id: (True, None),
        bare.id: (False, None),
        active.id: (False, None),
        deleted.id: (False, ruled_at),
    }


def _lifecycle(repository: SubscriptionRepository) -> SubscriptionLifecycleService:
    return SubscriptionLifecycleService(repository, CreditSegmentRepository(repository.session))


def _switch_offs(
    repository: SubscriptionRepository, sdk: RemnawaveSDK, uow: UnitOfWork
) -> SwitchOffService:
    session = repository.session
    return SwitchOffService(
        repository, SettingsRepository(session), _lifecycle(repository), sdk, uow
    )


async def _on_panel(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    store: FakeUserStore,
    status: SubscriptionStatus,
) -> SubscriptionDto:
    subscription = await _subscription(subscription_repository, user_repository, status)
    payload = _user_payload(
        user_id=subscription.remnawave_user_id,
        username=f"rs_{subscription.remnawave_user_id}",
        expire_at=subscription.expire_at,
    )
    payload["status"] = status.value
    store[subscription.remnawave_user_id] = payload
    return subscription


async def _lifted_by(session: AsyncSession, subscription_id: int) -> dict[str, Optional[str]]:
    rows = await session.scalars(
        select(SubscriptionSwitchOff).where(
            SubscriptionSwitchOff.subscription_id == subscription_id
        )
    )
    return {row.source: row.lifted_by for row in rows}


def _sources(subscription: SubscriptionDto) -> list[SwitchOffSource]:
    return sorted(off.source for off in subscription.switch_offs)


async def test_own_switch_off_echo_adds_no_panel_reason(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
) -> None:
    subscription = await _subscription(
        subscription_repository, user_repository, SubscriptionStatus.ACTIVE
    )
    await _switch_offs(subscription_repository, remnawave_sdk, uow).claim(
        subscription.id, SwitchOffSource.ADMIN, reason=HoldReason.OTHER
    )

    async with uow:
        echoed = await _lifecycle(subscription_repository).sync_status(
            subscription.id, SubscriptionStatus.DISABLED
        )

    assert echoed.status is SubscriptionStatus.DISABLED
    assert _sources(echoed) == [SwitchOffSource.ADMIN]


async def test_panel_disable_without_reason_adds_panel(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    subscription = await _subscription(
        subscription_repository, user_repository, SubscriptionStatus.ACTIVE
    )

    async with uow:
        synced = await _lifecycle(subscription_repository).sync_status(
            subscription.id, SubscriptionStatus.DISABLED
        )

    assert _sources(synced) == [SwitchOffSource.PANEL]
    assert not synced.renewal_allowed


async def test_leaving_disabled_lifts_all(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    now = datetime_now()
    await subscription_repository.add_switch_off(subscription.id, SwitchOffSource.EXPIRY, now=now)
    await subscription_repository.add_switch_off(
        subscription.id, SwitchOffSource.ADMIN, now=now, reason=HoldReason.OTHER
    )

    async with uow:
        synced = await _lifecycle(subscription_repository).sync_status(
            subscription.id, SubscriptionStatus.ACTIVE
        )

    assert synced.switch_offs == []
    assert await _lifted_by(session, subscription.id) == {"EXPIRY": "PANEL", "ADMIN": "PANEL"}


@pytest.mark.parametrize("target", [SubscriptionStatus.ACTIVE, SubscriptionStatus.LIMITED])
async def test_resync_of_live_row_keeps_inflight_claim(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
    target: SubscriptionStatus,
) -> None:
    subscription = await _subscription(
        subscription_repository, user_repository, SubscriptionStatus.ACTIVE
    )
    await _switch_offs(subscription_repository, remnawave_sdk, uow).claim(
        subscription.id, SwitchOffSource.ADMIN, reason=HoldReason.OTHER
    )

    async with uow:
        synced = await _lifecycle(subscription_repository).sync_status(subscription.id, target)

    assert synced.status is target
    assert _sources(synced) == [SwitchOffSource.ADMIN]


async def test_release_turns_on_only_when_last(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscription = await _on_panel(
        subscription_repository, user_repository, remnawave_store, SubscriptionStatus.DISABLED
    )
    now = datetime_now()
    await subscription_repository.add_switch_off(subscription.id, SwitchOffSource.EXPIRY, now=now)
    await subscription_repository.add_switch_off(
        subscription.id, SwitchOffSource.ADMIN, now=now, reason=HoldReason.OTHER
    )
    calls: list[str] = []
    enable_user = remnawave_sdk.users.enable_user

    async def counted(user_id: int) -> Any:
        calls.append("enable_user")
        return await enable_user(user_id)

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", counted)
    service = _switch_offs(subscription_repository, remnawave_sdk, uow)

    still_off = await service.release(
        subscription.id, SwitchOffSource.EXPIRY, SwitchOffLiftedBy.PAYMENT
    )
    assert calls == []
    assert still_off.status is SubscriptionStatus.DISABLED
    assert _sources(still_off) == [SwitchOffSource.ADMIN]

    on = await service.release(subscription.id, SwitchOffSource.ADMIN, SwitchOffLiftedBy.ADMIN)
    assert calls == ["enable_user"]
    assert on.status is SubscriptionStatus.ACTIVE
    assert on.switch_offs == []
    assert remnawave_store[subscription.remnawave_user_id]["status"] == "ACTIVE"
    assert await _lifted_by(session, subscription.id) == {"EXPIRY": "PAYMENT", "ADMIN": "ADMIN"}


async def test_release_recheck_switches_back_off(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscription = await _on_panel(
        subscription_repository, user_repository, remnawave_store, SubscriptionStatus.DISABLED
    )
    await subscription_repository.add_switch_off(
        subscription.id, SwitchOffSource.ADMIN, now=datetime_now(), reason=HoldReason.OTHER
    )
    enable_user = remnawave_sdk.users.enable_user

    async def blacklisted_meanwhile(user_id: int) -> Any:
        response = await enable_user(user_id)
        async with uow:
            await subscription_repository.add_switch_off(
                subscription.id, SwitchOffSource.BLACKLIST, now=datetime_now()
            )
        return response

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", blacklisted_meanwhile)

    kept = await _switch_offs(subscription_repository, remnawave_sdk, uow).release(
        subscription.id, SwitchOffSource.ADMIN, SwitchOffLiftedBy.ADMIN
    )

    assert kept.status is SubscriptionStatus.DISABLED
    assert _sources(kept) == [SwitchOffSource.BLACKLIST]
    assert remnawave_store[subscription.remnawave_user_id]["status"] == "DISABLED"
    assert remnawave_store[subscription.remnawave_user_id]["droppedConnections"] == 1


async def test_abandon_closes_the_claim_as_superseded(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
) -> None:
    subscription = await _subscription(
        subscription_repository, user_repository, SubscriptionStatus.ACTIVE
    )
    service = _switch_offs(subscription_repository, remnawave_sdk, uow)
    await service.claim(subscription.id, SwitchOffSource.BLACKLIST)

    abandoned = await service.abandon(subscription.id, SwitchOffSource.BLACKLIST)

    assert abandoned.switch_offs == []
    assert await _lifted_by(session, subscription.id) == {"BLACKLIST": "SUPERSEDED"}


async def test_release_all_lifts_every_reason_and_turns_on(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    subscription = await _on_panel(
        subscription_repository, user_repository, remnawave_store, SubscriptionStatus.DISABLED
    )
    now = datetime_now()
    await subscription_repository.add_switch_off(subscription.id, SwitchOffSource.CHANNEL, now=now)
    await subscription_repository.add_switch_off(subscription.id, SwitchOffSource.PANEL, now=now)

    on = await _switch_offs(subscription_repository, remnawave_sdk, uow).release_all(
        subscription.id, SwitchOffLiftedBy.ADMIN
    )

    assert on.status is SubscriptionStatus.ACTIVE
    assert await _lifted_by(session, subscription.id) == {"CHANNEL": "ADMIN", "PANEL": "ADMIN"}


@pytest.mark.parametrize(
    ("source", "renewable"),
    [
        (SwitchOffSource.ADMIN, False),
        (SwitchOffSource.BLACKLIST, False),
        (SwitchOffSource.PANEL, False),
        (SwitchOffSource.EXPIRY, True),
    ],
)
async def test_refund_into_the_past_keeps_the_switch_off(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
    source: SwitchOffSource,
    renewable: bool,
) -> None:
    subscription = await _subscription(subscription_repository, user_repository)
    await subscription_repository.add_switch_off(
        subscription.id,
        source,
        now=datetime_now(),
        reason=HoldReason.OTHER if source is SwitchOffSource.ADMIN else None,
    )
    days = (subscription.expire_at - datetime_now()).days + 2

    async with uow:
        refunded = await _lifecycle(subscription_repository).shorten_after_refund(
            subscription.id,
            days=days,
            payment_key=None,
            paid=Decimal(0),
            unlimited=False,
            now=datetime_now(),
        )

    assert refunded.status is SubscriptionStatus.DISABLED
    assert _sources(refunded) == [source]
    assert refunded.renewal_allowed is renewable
    if source is SwitchOffSource.EXPIRY:
        assert refunded.customer_status is SubscriptionStatus.EXPIRED


async def test_release_keeps_a_hold_placed_again_meanwhile(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscription = await _on_panel(
        subscription_repository, user_repository, remnawave_store, SubscriptionStatus.DISABLED
    )
    now = datetime_now()
    await subscription_repository.add_switch_off(
        subscription.id,
        SwitchOffSource.ADMIN,
        now=now,
        until=now - timedelta(minutes=1),
        reason=HoldReason.OTHER,
    )
    extended = now + timedelta(days=3)
    enable_user = remnawave_sdk.users.enable_user

    async def extended_meanwhile(user_id: int) -> Any:
        response = await enable_user(user_id)
        async with uow:
            await subscription_repository.add_switch_off(
                subscription.id,
                SwitchOffSource.ADMIN,
                now=datetime_now(),
                until=extended,
                reason=HoldReason.TORRENT,
            )
        return response

    monkeypatch.setattr(remnawave_sdk.users, "enable_user", extended_meanwhile)

    kept = await _switch_offs(subscription_repository, remnawave_sdk, uow).release(
        subscription.id, SwitchOffSource.ADMIN, SwitchOffLiftedBy.TIMER
    )

    assert kept.status is SubscriptionStatus.DISABLED
    hold = kept.admin_hold
    assert hold is not None and hold.until == extended
    assert remnawave_store[subscription.remnawave_user_id]["status"] == "DISABLED"
    assert remnawave_store[subscription.remnawave_user_id]["droppedConnections"] == 1

from datetime import datetime, timedelta
from typing import Any, Final

import pytest
from remnapy import RemnawaveSDK
from remnapy.enums import TrafficLimitStrategy
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MB_TO_BYTES
from app.core.db.models import EventOutboxEntry
from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role, SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    PermissionDeniedError,
    RemnawavePanelUnavailableError,
    ValidationError,
)
from app.core.ports import EventPublisher
from app.core.utils.time import datetime_now, truncate_to_ms
from app.modules.settings import SettingsRepository
from app.modules.settings.dto import UpdateGraceSettingsDto
from app.modules.subscriptions.credit_segment_repository import CreditSegmentRepository
from app.modules.subscriptions.dto import (
    ExtendSubscriptionDto,
    SubscriptionDto,
    UpdateSubscriptionDto,
)
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.unlimited import expiry_after
from app.modules.subscriptions.usecases import ExtendSubscriptionUseCase
from app.modules.users.dto import UserDto
from app.modules.users.repository import UserRepository
from tests.fakes.remnawave import FakeUserStore, _user_payload
from tests.modules.subscriptions.factories import create_subscription

OWNER: Final[UserDto] = UserDto(login="owner", name="owner", role=Role.OWNER, language=Locale.EN)
REGULAR_USER: Final[UserDto] = UserDto(id=2, name="Bob", role=Role.USER, language=Locale.EN)


def _use_case(
    subscription_repository: SubscriptionRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
) -> ExtendSubscriptionUseCase:
    session = subscription_repository.session
    return ExtendSubscriptionUseCase(
        subscription_repository,
        UserRepository(session),
        remnawave_sdk,
        event_publisher,
        uow,
        SubscriptionLifecycleService(subscription_repository, CreditSegmentRepository(session)),
        SettingsRepository(session),
    )


async def _subscription(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    store: FakeUserStore,
    panel_id: int,
    expire_at: datetime,
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE,
) -> SubscriptionDto:
    expire_at = truncate_to_ms(expire_at)
    subscription = await create_subscription(
        subscription_repository,
        user_repository,
        telegram_id=panel_id,
        remnawave_user_id=panel_id,
        status=status,
        expire_at=expire_at,
    )
    store[panel_id] = _user_payload(
        user_id=panel_id, username=f"rs_{panel_id}", expire_at=expire_at
    )
    # a refusal rolls the usecase's transaction back; the setup must outlive it
    await subscription_repository.session.commit()
    return subscription


def _panel_expire_at(store: FakeUserStore, panel_id: int) -> datetime:
    return datetime.fromisoformat(str(store[panel_id]["expireAt"]).replace("Z", "+00:00"))


async def _edit_payloads(session: AsyncSession, subscription_id: int) -> list[dict[str, Any]]:
    return list(
        await session.scalars(
            select(EventOutboxEntry.payload)
            .where(EventOutboxEntry.event_type == "SubscriptionEditedEvent")
            .where(EventOutboxEntry.payload["subscription_id"].as_integer() == subscription_id)
        )
    )


async def test_extend_adds_days_to_the_locked_expiry(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
) -> None:
    target = await _subscription(
        subscription_repository,
        user_repository,
        remnawave_store,
        96_001,
        datetime_now() + timedelta(days=10),
    )

    extended = await _use_case(subscription_repository, remnawave_sdk, uow, event_publisher)(
        OWNER, ExtendSubscriptionDto(subscription_id=target.id, days=5)
    )

    expected = target.expire_at + timedelta(days=5)
    assert extended.expire_at == expected
    assert (await subscription_repository.get_by_id(target.id)).expire_at == expected
    assert truncate_to_ms(_panel_expire_at(remnawave_store, 96_001)) == expected
    payloads = await _edit_payloads(session, target.id)
    assert [(p["action"], p["changed_fields"]) for p in payloads] == [("extend", ["expire_at"])]


async def test_extend_keeps_a_renewal_that_landed_first(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _subscription(
        subscription_repository,
        user_repository,
        remnawave_store,
        96_002,
        datetime_now() + timedelta(days=10),
    )
    renewed = target.expire_at + timedelta(days=30)
    real_lock = subscription_repository.get_by_id_for_update

    async def renewal_before_lock(subscription_id: int) -> SubscriptionDto:
        # a purchase committed between the unlocked read and the lock
        monkeypatch.setattr(subscription_repository, "get_by_id_for_update", real_lock)
        await subscription_repository.update(
            UpdateSubscriptionDto(subscription_id=subscription_id, expire_at=renewed)
        )
        return await real_lock(subscription_id)

    monkeypatch.setattr(subscription_repository, "get_by_id_for_update", renewal_before_lock)

    extended = await _use_case(subscription_repository, remnawave_sdk, uow, event_publisher)(
        OWNER, ExtendSubscriptionDto(subscription_id=target.id, days=5)
    )

    assert extended.expire_at == renewed + timedelta(days=5)
    assert truncate_to_ms(_panel_expire_at(remnawave_store, 96_002)) == renewed + timedelta(days=5)


async def test_extend_refuses_unlimited(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
) -> None:
    target = await _subscription(
        subscription_repository,
        user_repository,
        remnawave_store,
        96_003,
        expiry_after(datetime_now(), 0, exact_days=True),
    )
    panel_before = dict(remnawave_store[96_003])

    with pytest.raises(ValidationError) as error:
        await _use_case(subscription_repository, remnawave_sdk, uow, event_publisher)(
            OWNER, ExtendSubscriptionDto(subscription_id=target.id, days=5)
        )

    assert error.value.code is ErrorCode.SUBSCRIPTION_UNLIMITED
    assert (await subscription_repository.get_by_id(target.id)).expire_at == target.expire_at
    assert remnawave_store[96_003] == panel_before


async def test_extend_refuses_a_still_past_expiry(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
) -> None:
    target = await _subscription(
        subscription_repository,
        user_repository,
        remnawave_store,
        96_004,
        datetime_now() - timedelta(days=10),
        SubscriptionStatus.EXPIRED,
    )

    with pytest.raises(ValidationError) as error:
        await _use_case(subscription_repository, remnawave_sdk, uow, event_publisher)(
            OWNER, ExtendSubscriptionDto(subscription_id=target.id, days=5)
        )

    assert error.value.code is ErrorCode.SUBSCRIPTION_EXPIRE_AT_IN_PAST
    assert (await subscription_repository.get_by_id(target.id)).expire_at == target.expire_at


async def test_extend_takes_a_subscription_out_of_grace(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    settings_repository: SettingsRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
) -> None:
    await settings_repository.update_grace_settings(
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
    target = await _subscription(
        subscription_repository,
        user_repository,
        remnawave_store,
        96_005,
        datetime_now() - timedelta(days=1),
        SubscriptionStatus.EXPIRED,
    )
    await subscription_repository.set_term_anchor_day(target.id, 5)
    grace_until = truncate_to_ms(datetime_now() + timedelta(days=2))
    payload = _user_payload(
        user_id=96_005,
        username="rs_96005",
        expire_at=grace_until,
        traffic_limit_bytes=512 * MB_TO_BYTES,
        traffic_limit_strategy="DAY",
    )
    payload["tag"] = "GRACE"
    remnawave_store[96_005] = payload
    target = await subscription_repository.set_grace_until(target.id, grace_until)

    extended = await _use_case(subscription_repository, remnawave_sdk, uow, event_publisher)(
        OWNER, ExtendSubscriptionDto(subscription_id=target.id, days=5)
    )

    expected = target.expire_at + timedelta(days=5)
    assert extended.expire_at == expected
    assert extended.grace_until is None
    assert extended.term_anchor_day is None
    assert extended.status is SubscriptionStatus.ACTIVE
    panel = remnawave_store[96_005]
    assert truncate_to_ms(_panel_expire_at(remnawave_store, 96_005)) == expected
    assert panel["tag"] != "GRACE"
    assert panel["trafficLimitStrategy"] == target.traffic_limit_strategy


async def test_extend_keeps_the_row_when_the_panel_fails(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = await _subscription(
        subscription_repository,
        user_repository,
        remnawave_store,
        96_006,
        datetime_now() + timedelta(days=10),
    )

    async def failing_update_user(request: object) -> object:
        raise RemnawavePanelUnavailableError("panel down")

    monkeypatch.setattr(remnawave_sdk.users, "update_user", failing_update_user)

    with pytest.raises(RemnawavePanelUnavailableError):
        await _use_case(subscription_repository, remnawave_sdk, uow, event_publisher)(
            OWNER, ExtendSubscriptionDto(subscription_id=target.id, days=5)
        )

    assert (await subscription_repository.get_by_id(target.id)).expire_at == target.expire_at


async def test_extend_needs_update_permission(
    subscription_repository: SubscriptionRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
    event_publisher: EventPublisher,
) -> None:
    with pytest.raises(PermissionDeniedError):
        await _use_case(subscription_repository, remnawave_sdk, uow, event_publisher)(
            REGULAR_USER, ExtendSubscriptionDto(subscription_id=1, days=5)
        )

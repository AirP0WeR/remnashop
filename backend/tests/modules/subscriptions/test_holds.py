from datetime import timedelta
from typing import Optional

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.utils.time import datetime_now
from app.modules.subscriptions.credit_segment_repository import CreditSegmentRepository
from app.modules.subscriptions.dto import HoldReason, SubscriptionDto
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users.repository import UserRepository
from tests.modules.subscriptions.factories import create_subscription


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
    return await subscription_repository.set_hold(
        created.id,
        held_at=now - timedelta(hours=1),
        until=None if until_delta is None else now + until_delta,
        reason=HoldReason.TORRENT,
        comment="note",
    )


async def test_set_and_clear_hold_round_trip(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    held = await _held(subscription_repository, user_repository, 1)
    assert held.is_held
    assert held.held_at is not None and held.hold_until is not None
    assert held.hold_reason is HoldReason.TORRENT
    assert held.hold_comment == "note"

    cleared = await subscription_repository.clear_hold(held.id)
    assert not cleared.is_held
    assert cleared.held_at is None and cleared.hold_until is None
    assert cleared.hold_reason is None and cleared.hold_comment is None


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

    result = await subscription_repository.list_due_holds(datetime_now(), 10)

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

    assert result.is_held is False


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
    assert result.is_held is True


async def test_mark_deleted_clears_hold(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    held = await _held(subscription_repository, user_repository, 8)

    deleted = await subscription_repository.mark_deleted(held.id)

    assert deleted.is_held is False
    assert deleted.hold_reason is None and deleted.hold_comment is None


async def test_hold_check_constraint_rejects_reason_without_held_at(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    created = await create_subscription(
        subscription_repository, user_repository, telegram_id=7009, remnawave_user_id=7000109
    )
    with pytest.raises(IntegrityError):
        await subscription_repository.session.execute(
            text("UPDATE subscriptions SET hold_reason = 'TORRENT' WHERE id = :id"),
            {"id": created.id},
        )

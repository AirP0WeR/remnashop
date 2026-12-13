from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import Role
from app.core.utils.time import datetime_now
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.stats_repository import SubscriptionStatsRepository
from app.modules.users.repository import UserRepository
from app.modules.users.stats_repository import UserStatsRepository
from tests.modules.subscriptions.factories import create_subscription


async def test_deleted_users_leave_registrations_and_trials(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
) -> None:
    kept = await create_subscription(
        subscription_repository, user_repository, telegram_id=1, remnawave_user_id=1, is_trial=True
    )
    deleted = await create_subscription(
        subscription_repository, user_repository, telegram_id=2, remnawave_user_id=2, is_trial=True
    )
    await user_repository.anonymize(deleted.user_id)
    start, end = datetime_now() - timedelta(hours=1), datetime_now() + timedelta(hours=1)

    registrations = await UserStatsRepository(session).list_registrations(start, end, Role.USER)
    trials = await SubscriptionStatsRepository(session).list_trials_started(start, end)

    assert [user_id for user_id, _ in registrations] == [kept.user_id]
    assert [user_id for user_id, _, _ in trials] == [kept.user_id]
    counts = await UserStatsRepository(session).count_total_and_new(Role.USER, start)
    assert (counts.total, counts.new) == (1, 1)

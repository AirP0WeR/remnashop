from app.core.enums import SubscriptionStatus
from app.core.utils.time import datetime_now
from app.modules.subscriptions.domain import owned_active
from app.modules.subscriptions.dto import CreateSubscriptionDto
from app.modules.subscriptions.events import SwitchOffSource
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users.repository import UserRepository
from tests.modules.subscriptions.factories import create_subscription


async def test_owned_active_picks_what_the_active_query_selects(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    first = await create_subscription(
        subscription_repository, user_repository, telegram_id=91090, remnawave_user_id=91090
    )
    for offset, status in enumerate(SubscriptionStatus, start=1):
        row = await subscription_repository.create(
            CreateSubscriptionDto(
                user_id=first.user_id,
                remnawave_user_id=91090 + offset,
                status=status,
                is_trial=False,
                traffic_limit=first.traffic_limit,
                device_limit=first.device_limit,
                expire_at=first.expire_at,
                url=f"https://example.com/sub/{91090 + offset}",
                plan_snapshot=first.plan_snapshot,
            )
        )
        if status is SubscriptionStatus.DISABLED:
            switched_off = await subscription_repository.create(
                CreateSubscriptionDto(
                    user_id=first.user_id,
                    remnawave_user_id=91190 + offset,
                    status=status,
                    is_trial=False,
                    traffic_limit=first.traffic_limit,
                    device_limit=first.device_limit,
                    expire_at=first.expire_at,
                    url=f"https://example.com/sub/{91190 + offset}",
                    plan_snapshot=first.plan_snapshot,
                )
            )
            await subscription_repository.add_switch_off(
                switched_off.id, SwitchOffSource.EXPIRY, now=datetime_now()
            )
        assert row.status is status

    live = await subscription_repository.get_live_by_user(first.user_id)
    active = await subscription_repository.get_active_by_user(first.user_id)

    assert [s.id for s in owned_active(live)] == [s.id for s in active]
    assert any(s.disabled_by_expiry for s in live)  # the case the filter must drop

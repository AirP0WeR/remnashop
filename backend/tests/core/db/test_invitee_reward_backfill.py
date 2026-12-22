import importlib
from types import ModuleType
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.models.event_log import EventLogEntry
from app.core.enums import ReferralRewardType
from app.core.events import EventCategory
from app.core.outbox_event_publisher import _build_payload
from app.core.utils.time import datetime_now
from app.modules.referrals.events import InviteeRewardIssuedEvent
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository

_MIGRATION: Final[ModuleType] = importlib.import_module(
    "app.core.db.migrations.versions.1082_invitee_reward_received"
)


async def test_backfill_sums_the_rewards_the_log_holds(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    invited = await user_repository.create(CreateUserDto(name="invited", telegram_id=92_001))
    other = await user_repository.create(CreateUserDto(name="other", telegram_id=92_002))
    for reward_type, amount in (
        (ReferralRewardType.EXTRA_DAYS, 5),
        (ReferralRewardType.EXTRA_DAYS, 3),
        (ReferralRewardType.POINTS, 40),
    ):
        event = InviteeRewardIssuedEvent(user=invited, reward_type=reward_type, amount=amount)
        session.add(
            EventLogEntry(
                category=EventCategory.REFERRAL,
                event_type=type(event).__name__,
                occurred_at=datetime_now(),
                payload=_build_payload(event),
                target_id=invited.id,
            )
        )
    await session.flush()

    await session.execute(text(_MIGRATION._BACKFILL))
    session.expire_all()

    marked = await user_repository.find_by_id(invited.id)
    untouched = await user_repository.find_by_id(other.id)
    assert marked is not None and untouched is not None
    assert (marked.invitee_reward_days, marked.invitee_reward_points) == (8, 40)
    assert (untouched.invitee_reward_days, untouched.invitee_reward_points) == (0, 0)

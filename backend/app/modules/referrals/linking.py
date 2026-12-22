from decimal import Decimal
from typing import Optional

from app.core.actor import Actor
from app.core.enums import PurchaseType, ReferralRewardType
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.ports import EventPublisher
from app.modules.referrals.dto import (
    AssignReferralRewardsDto,
    InvitedUserLinkDto,
    ReferralDto,
    ReferralLevel,
    ReferralSettingsDto,
)
from app.modules.referrals.events import InviteeRewardIssuedEvent
from app.modules.referrals.repository import ReferralRepository
from app.modules.transactions import TransactionDto, TransactionRepository
from app.modules.users import UserDto, UserRepository, assert_manageable, get_visible_target


async def closes_cycle(repository: ReferralRepository, referrer_id: int, user_id: int) -> bool:
    # walking up from the referrer to the chain's root: meeting the user means a
    # cycle; the whole way, since an attached user may bring a downline of any depth
    current_id: Optional[int] = referrer_id
    seen: set[int] = set()
    while current_id is not None and current_id not in seen:
        if current_id == user_id:
            return True
        seen.add(current_id)
        edge = await repository.find_by_referred_id(current_id)
        current_id = edge.referrer_id if edge is not None else None
    return False


async def edge_level(repository: ReferralRepository, referrer_id: int, max_level: int) -> int:
    parent_edge = await repository.find_by_referred_id(referrer_id)
    if parent_edge is None:
        return ReferralLevel.FIRST
    return min(parent_edge.level + 1, max_level)


async def reward_invitee(
    user_repository: UserRepository,
    event_publisher: EventPublisher,
    user: UserDto,
    settings: ReferralSettingsDto,
) -> None:
    amount = settings.invitee_reward_amount
    if not settings.enabled or amount <= 0:
        return
    if settings.invitee_reward_type is ReferralRewardType.EXTRA_DAYS:
        await user_repository.credit_bonus_days(user.id, amount)
        await user_repository.record_invitee_reward(user.id, days=amount)
    else:
        await user_repository.credit_points(user.id, Decimal(amount))
        await user_repository.record_invitee_reward(user.id, points=amount)
    await event_publisher.publish(
        InviteeRewardIssuedEvent(user=user, reward_type=settings.invitee_reward_type, amount=amount)
    )


async def current_link_for_attach(
    repository: ReferralRepository,
    settings: ReferralSettingsDto,
    referrer: UserDto,
    user: UserDto,
) -> Optional[ReferralDto]:
    """Refusals no admin choice overrides; returns the user's current link."""
    if await closes_cycle(repository, referrer.id, user.id):
        raise ValidationError(
            f"User '{user.id}' can't be invited by '{referrer.id}': a cycle",
            code=ErrorCode.REFERRAL_CYCLE,
        )
    edge = await repository.find_by_referred_id(user.id)
    if edge is not None and edge.referrer_id == referrer.id:
        raise ConflictError(
            f"User '{user.id}' is already invited by '{referrer.id}'",
            code=ErrorCode.REFERRER_ALREADY_SET,
        )
    return edge


async def own_link(repository: ReferralRepository, referrer_id: int, user_id: int) -> ReferralDto:
    edge = await repository.find_by_referred_id(user_id)
    if edge is None or edge.referrer_id != referrer_id:
        raise NotFoundError(
            f"User '{user_id}' isn't invited by '{referrer_id}'",
            code=ErrorCode.REFERRAL_NOT_FOUND,
        )
    return edge


async def link_parties(
    user_repository: UserRepository,
    actor: Actor,
    data: InvitedUserLinkDto,
    *,
    for_update: bool,
) -> tuple[UserDto, UserDto]:
    """(referrer, invited user), both within the actor's reach; locked in id
    order so two opposite links can't deadlock."""
    users: dict[int, UserDto] = {}
    for user_id in sorted({data.referrer_id, data.referred_id}):
        users[user_id] = await get_visible_target(
            user_repository, actor, user_id, for_update=for_update
        )
        assert_manageable(actor, users[user_id])
    return users[data.referrer_id], users[data.referred_id]


def past_reward_payments(
    user_id: int, orders: list[TransactionDto]
) -> list[AssignReferralRewardsDto]:
    """A user's paid orders as reward assignments, oldest first; AssignReferralRewards
    decides each one as it would have at payment time, under today's settings."""
    payments = []
    for order in orders:
        # a migrated order may be issued without a subscription id of its own
        subscription_id = order.fulfilled_subscription_id or order.target_subscription_id
        # a free order earns nothing; an unissued one is rewarded once it's issued
        if order.final_price <= 0 or order.fulfilled_at is None or subscription_id is None:
            continue
        payments.append(
            AssignReferralRewardsDto(
                user_id=user_id,
                subscription_id=subscription_id,
                is_new_purchase=order.purchase_type is PurchaseType.NEW,
                payment_key=order.idempotency_key,
            )
        )
    return payments


async def unrewarded_past_payments(
    referral_repository: ReferralRepository,
    transaction_repository: TransactionRepository,
    user_id: int,
) -> list[AssignReferralRewardsDto]:
    """Past payments nobody up the old chain was rewarded for, reversed rewards
    included: a payment pays out once, whoever invited the user at the time."""
    payments = past_reward_payments(
        user_id, await transaction_repository.list_paid_by_user(user_id)
    )
    rewarded = await referral_repository.rewarded_payment_keys(
        [payment.payment_key for payment in payments]
    )
    return [payment for payment in payments if payment.payment_key not in rewarded]

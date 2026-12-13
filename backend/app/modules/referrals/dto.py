from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import IntEnum, auto
from typing import Final, Optional

from app.core.constants import (
    DEFAULT_PAGE_SIZE,
    DEFAULT_REFERRAL_INVITE_MAX_ACTIVE,
    DEFAULT_REFERRAL_INVITE_TTL_HOURS,
    DEFAULT_UNLIMITED_REWARD_DAYS,
    ZERO_AMOUNT,
)
from app.core.dto import BaseDto, TimestampMixin
from app.core.enums import (
    Currency,
    InviteeRewardTrigger,
    ReferralAccrualStrategy,
    ReferralLinkMode,
    ReferralRewardStrategy,
    ReferralRewardType,
)
from app.modules.users import UserDto


class ReferralLevel(IntEnum):
    FIRST = auto()
    SECOND = auto()
    THIRD = auto()


# ten years; keeps a typo out of the int32 column
MAX_BONUS_DAYS: Final[int] = 3650
MAX_REFERRAL_LEVEL: Final[int] = max(ReferralLevel)
# a month; referral_settings stores both as SmallInteger
MAX_INVITE_TTL_HOURS: Final[int] = 720
MAX_INVITE_MAX_ACTIVE: Final[int] = 20
# every level always has an amount; max_level decides which of them pay
DEFAULT_REWARD_AMOUNTS: Final[dict[int, Decimal]] = {
    level: Decimal(1) for level in range(1, MAX_REFERRAL_LEVEL + 1)
}


class ReferralInviteDto(BaseDto, TimestampMixin):
    owner_id: int
    token: str
    expires_at: datetime
    used_at: Optional[datetime] = None
    used_by_id: Optional[int] = None


class ReferralDto(BaseDto, TimestampMixin):
    referrer_id: Optional[int] = None
    referred_id: int
    level: int
    invitee_reward_due: bool = False


class ReferralRewardDto(BaseDto, TimestampMixin):
    referral_id: Optional[int] = None
    referrer_id: Optional[int] = None
    subscription_id: Optional[int] = None
    payment_key: str
    type: ReferralRewardType
    amount: Decimal
    # owner of the subscription whose payment earned it; filled by queries only
    buyer_id: Optional[int] = None


class ReferralSettingsDto(BaseDto, TimestampMixin):
    enabled: bool = False
    max_level: int = 1
    accrual_strategy: ReferralAccrualStrategy = ReferralAccrualStrategy.FIRST_PAYMENT
    reward_type: ReferralRewardType = ReferralRewardType.EXTRA_DAYS
    reward_strategy: ReferralRewardStrategy = ReferralRewardStrategy.AMOUNT
    reward_amounts: dict[int, Decimal] = field(default_factory=lambda: dict(DEFAULT_REWARD_AMOUNTS))
    # EXTRA_DAYS only: no days for someone who never paid for a subscription
    days_require_paid_subscription: bool = True
    # EXTRA_DAYS + PERCENT: the days an unlimited purchase counts as
    unlimited_reward_days: int = DEFAULT_UNLIMITED_REWARD_DAYS
    # what a user registering through a link gets; 0 = nothing
    invitee_reward_type: ReferralRewardType = ReferralRewardType.EXTRA_DAYS
    invitee_reward_amount: int = 0
    invitee_reward_trigger: InviteeRewardTrigger = InviteeRewardTrigger.REGISTRATION
    link_mode: ReferralLinkMode = ReferralLinkMode.PERMANENT
    invite_ttl_hours: int = DEFAULT_REFERRAL_INVITE_TTL_HOURS
    invite_max_active: int = DEFAULT_REFERRAL_INVITE_MAX_ACTIVE
    # not stored here: pricing's anchor, what a PERCENT points reward is counted in
    anchor_currency: Optional[Currency] = None


@dataclass(frozen=True, kw_only=True)
class TopReferrerDto:
    user_id: int
    name: str
    invited: int


@dataclass(frozen=True, kw_only=True)
class ReferralRevenueDto:
    # what the user's downline has paid, converted to one report currency
    amount: Decimal
    currency: Currency
    paying_count: int


@dataclass(frozen=True, kw_only=True)
class ReferralStatsRewardDto:
    type: ReferralRewardType
    amount: Decimal
    created_at: Optional[datetime]
    # admin view only: who paid for it and how deep below this user they are
    buyer: Optional[UserDto] = None
    level: Optional[int] = None


@dataclass(frozen=True, kw_only=True)
class ReferralProgramDto:
    enabled: bool
    link_mode: ReferralLinkMode
    invite_max_active: int
    reward_type: ReferralRewardType
    reward_strategy: ReferralRewardStrategy
    reward_amounts: dict[int, Decimal]
    invitee_reward_type: ReferralRewardType
    invitee_reward_amount: int
    invitee_reward_trigger: InviteeRewardTrigger
    accrual_strategy: ReferralAccrualStrategy
    max_level: int


@dataclass(frozen=True, kw_only=True)
class ReferralStatsDto:
    referral_code: Optional[str]
    referrer_id: Optional[int]
    points: Decimal
    bonus_days: int
    counts_by_level: dict[int, int]
    rewards: list[ReferralStatsRewardDto]
    program: ReferralProgramDto


@dataclass(frozen=True, kw_only=True)
class UpdateReferralSettingsDto:
    # None = leave unchanged
    enabled: Optional[bool] = None
    max_level: Optional[int] = None
    accrual_strategy: Optional[ReferralAccrualStrategy] = None
    reward_type: Optional[ReferralRewardType] = None
    reward_strategy: Optional[ReferralRewardStrategy] = None
    reward_amounts: Optional[dict[int, Decimal]] = None
    days_require_paid_subscription: Optional[bool] = None
    unlimited_reward_days: Optional[int] = None
    invitee_reward_type: Optional[ReferralRewardType] = None
    invitee_reward_amount: Optional[int] = None
    invitee_reward_trigger: Optional[InviteeRewardTrigger] = None
    link_mode: Optional[ReferralLinkMode] = None
    invite_ttl_hours: Optional[int] = None
    invite_max_active: Optional[int] = None


@dataclass(frozen=True, kw_only=True)
class ReferralRewardTotalsDto:
    count: int
    # keyed by type: reward_type can change between payouts
    amounts: dict[ReferralRewardType, Decimal]


@dataclass(frozen=True, kw_only=True)
class UserReferralStatsDto:
    referral_code: Optional[str]
    referrer_id: Optional[int]
    points: Decimal
    bonus_days: int
    counts_by_level: dict[int, int]
    # the history itself is paged: ListUserReferralRewardsUseCase
    rewards: ReferralRewardTotalsDto
    referrer: Optional[UserDto] = None


@dataclass(frozen=True, kw_only=True)
class ListUserReferralRewardsDto:
    user_id: int
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, kw_only=True)
class ReferralListItemDto:
    referral: ReferralDto
    referred: Optional[UserDto]
    referrer: Optional[UserDto]
    rewards: ReferralRewardTotalsDto


@dataclass(frozen=True, kw_only=True)
class ReferralSummaryDto:
    total_count: int
    referrers_count: int
    rewarded_count: int
    reward_amounts: dict[ReferralRewardType, Decimal]

    @property
    def conversion_rate(self) -> Decimal:
        # share of referrals that earned at least one reward
        return Decimal(self.rewarded_count) / self.total_count if self.total_count else ZERO_AMOUNT


@dataclass(frozen=True, kw_only=True)
class DownlineEntryDto:
    referred_id: int
    parent_id: int
    # relative to the user whose downline this is
    depth: int
    created_at: Optional[datetime]


@dataclass(frozen=True, kw_only=True)
class InvitedUserDto:
    user: Optional[UserDto]
    # who invited them directly, when that isn't the downline's owner
    via: Optional[UserDto]
    depth: int
    created_at: Optional[datetime]
    reward_amounts: dict[ReferralRewardType, Decimal]


@dataclass(frozen=True, kw_only=True)
class AdjustUserPointsDto:
    user_id: int
    client_ip: str
    delta: Decimal


@dataclass(frozen=True, kw_only=True)
class AssignReferralRewardsDto:
    user_id: int
    subscription_id: int
    is_new_purchase: bool
    payment_key: str


@dataclass(frozen=True, kw_only=True)
class ReverseReferralRewardsDto:
    payment_key: str


@dataclass(frozen=True, kw_only=True)
class AttachReferralOnRegistrationDto:
    user_id: int
    referral_code: str


@dataclass(frozen=True, kw_only=True)
class InvitedUserLinkDto:
    referrer_id: int
    referred_id: int


@dataclass(frozen=True, kw_only=True)
class AttachInvitedUserPreviewDto:
    # set even when the referrer is staff hidden from the actor, who still has to reassign
    has_referrer: bool
    current_referrer: Optional[UserDto]
    # what reward_invitee would credit; 0 while the program or the reward is off
    invitee_reward_type: ReferralRewardType
    invitee_reward_amount: int
    # the user's paid orders that rewards could be assigned for after the fact
    past_paid_orders: int


@dataclass(frozen=True, kw_only=True)
class AttachInvitedUserDto:
    referrer_id: int
    referred_id: int
    reassign: bool
    reward_invitee: bool
    reward_past_payments: bool


@dataclass(frozen=True, kw_only=True)
class DetachInvitedUserPreviewDto:
    # active rewards the referrer earned through this link
    bonus_days: int
    points: Decimal


@dataclass(frozen=True, kw_only=True)
class DetachInvitedUserDto:
    referrer_id: int
    referred_id: int
    reverse_rewards: bool


@dataclass(frozen=True, kw_only=True)
class GetReferralSummaryDto:
    level: Optional[int] = None
    created_from: Optional[datetime] = None
    created_to: Optional[datetime] = None
    search: Optional[str] = None
    has_rewards: Optional[bool] = None
    reward_type: Optional[ReferralRewardType] = None


@dataclass(frozen=True, kw_only=True)
class OwnInvitedUserDto:
    # None: the account is gone
    name: Optional[str]
    level: int
    created_at: Optional[datetime]
    reward_amounts: dict[ReferralRewardType, Decimal]


@dataclass(frozen=True, kw_only=True)
class ListOwnInvitedUsersDto:
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, kw_only=True)
class ListInvitedUsersDto:
    user_id: int
    level: Optional[int] = None
    search: Optional[str] = None
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, kw_only=True)
class ListReferralsDto:
    level: Optional[int] = None
    created_from: Optional[datetime] = None
    created_to: Optional[datetime] = None
    search: Optional[str] = None
    has_rewards: Optional[bool] = None
    reward_type: Optional[ReferralRewardType] = None
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, kw_only=True)
class RedeemBonusDaysDto:
    subscription_id: int
    days: int


@dataclass(frozen=True, kw_only=True)
class BonusDaysRedemptionDto:
    subscription_id: int
    expire_at: datetime
    # balance left after the redemption
    bonus_days: int
    # the worker finishes the renewal; expire_at is still the old date
    pending: bool = False


@dataclass(frozen=True, kw_only=True)
class ResumeBonusRenewalDto:
    user_id: int
    subscription_id: int
    days: int
    idempotency_key: str
    # the worker's last try: a failure now is flagged instead of retried
    final_attempt: bool = False


@dataclass(frozen=True, kw_only=True)
class AdjustUserBonusDaysDto:
    user_id: int
    client_ip: str
    delta: int

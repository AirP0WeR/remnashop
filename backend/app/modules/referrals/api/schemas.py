from datetime import datetime
from decimal import Decimal
from typing import Annotated, Optional, TypeAlias

from pydantic import AliasPath, BaseModel, Field

from app.core.dto import ResponseModel
from app.core.enums import (
    Currency,
    InviteeRewardTrigger,
    ReferralAccrualStrategy,
    ReferralLinkMode,
    ReferralRewardStrategy,
    ReferralRewardType,
)
from app.modules.referrals.dto import (
    MAX_BONUS_DAYS,
    MAX_INVITE_MAX_ACTIVE,
    MAX_INVITE_TTL_HOURS,
    MAX_REFERRAL_LEVEL,
)

# the points columns are Numeric(12, 0)
_WholeDecimal: TypeAlias = Annotated[Decimal, Field(max_digits=12, decimal_places=0)]
_RewardLevel: TypeAlias = Annotated[int, Field(ge=1, le=MAX_REFERRAL_LEVEL)]


class ReferralSettingsResponse(ResponseModel):
    enabled: bool
    max_level: int
    accrual_strategy: ReferralAccrualStrategy
    reward_type: ReferralRewardType
    reward_strategy: ReferralRewardStrategy
    reward_amounts: dict[int, Decimal]
    days_require_paid_subscription: bool
    unlimited_reward_days: int
    invitee_reward_type: ReferralRewardType
    invitee_reward_amount: int
    invitee_reward_trigger: InviteeRewardTrigger
    link_mode: ReferralLinkMode
    invite_ttl_hours: int
    invite_max_active: int
    anchor_currency: Optional[Currency]


class UpdateReferralSettingsRequest(BaseModel):
    enabled: Optional[bool] = None
    max_level: Optional[int] = Field(default=None, ge=1, le=MAX_REFERRAL_LEVEL)
    accrual_strategy: Optional[ReferralAccrualStrategy] = None
    reward_type: Optional[ReferralRewardType] = None
    reward_strategy: Optional[ReferralRewardStrategy] = None
    reward_amounts: Optional[dict[_RewardLevel, _WholeDecimal]] = None
    days_require_paid_subscription: Optional[bool] = None
    unlimited_reward_days: Optional[int] = Field(default=None, ge=1, le=MAX_BONUS_DAYS)
    invitee_reward_type: Optional[ReferralRewardType] = None
    invitee_reward_amount: Optional[int] = Field(default=None, ge=0, le=MAX_BONUS_DAYS)
    invitee_reward_trigger: Optional[InviteeRewardTrigger] = None
    link_mode: Optional[ReferralLinkMode] = None
    invite_ttl_hours: Optional[int] = Field(default=None, ge=1, le=MAX_INVITE_TTL_HOURS)
    invite_max_active: Optional[int] = Field(default=None, ge=1, le=MAX_INVITE_MAX_ACTIVE)


class ReferralUserResponse(ResponseModel):
    id: int
    name: str
    username: Optional[str]
    telegram_id: Optional[int]
    email: Optional[str]


class ReferralRewardResponse(ResponseModel):
    type: ReferralRewardType
    amount: Decimal
    created_at: datetime
    # admin view only
    buyer: Optional[ReferralUserResponse] = None
    level: Optional[int] = None


class ReferralRevenueResponse(ResponseModel):
    amount: Decimal
    currency: Currency
    paying_count: int


class ReferralStatsResponse(ResponseModel):
    referral_code: Optional[str]
    referrer_id: Optional[int]
    points: Decimal
    bonus_days: int
    counts_by_level: dict[int, int]
    reward_count: int = Field(validation_alias=AliasPath("rewards", "count"))
    reward_amounts: dict[ReferralRewardType, Decimal] = Field(
        validation_alias=AliasPath("rewards", "amounts")
    )
    referrer: Optional[ReferralUserResponse] = None


class ReferralRewardPageResponse(ResponseModel):
    items: list[ReferralRewardResponse]
    total: int


class ReferralProgramResponse(ResponseModel):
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


class OwnReferralStatsResponse(ResponseModel):
    referral_code: Optional[str]
    referrer_id: Optional[int]
    points: Decimal
    bonus_days: int
    counts_by_level: dict[int, int]
    rewards: list[ReferralRewardResponse]
    # never set here; kept so the cabinet's shape doesn't change
    referrer: Optional[ReferralUserResponse] = None
    program: ReferralProgramResponse


class ReferralListItemResponse(ResponseModel):
    id: int = Field(validation_alias=AliasPath("referral", "id"))
    level: int = Field(validation_alias=AliasPath("referral", "level"))
    created_at: datetime = Field(validation_alias=AliasPath("referral", "created_at"))
    referred: Optional[ReferralUserResponse]
    referrer: Optional[ReferralUserResponse]
    reward_count: int = Field(validation_alias=AliasPath("rewards", "count"))
    reward_amounts: dict[ReferralRewardType, Decimal] = Field(
        validation_alias=AliasPath("rewards", "amounts")
    )


class ReferralPageResponse(ResponseModel):
    items: list[ReferralListItemResponse]
    total: int


class ReferralSummaryResponse(ResponseModel):
    total_count: int
    referrers_count: int
    rewarded_count: int
    conversion_rate: Decimal
    reward_amounts: dict[ReferralRewardType, Decimal]


class PointsBalanceResponse(ResponseModel):
    points: Decimal


class BonusDaysBalanceResponse(ResponseModel):
    bonus_days: int


class ReferralCodeResponse(ResponseModel):
    referral_code: Optional[str]


class AdjustPointsRequest(BaseModel):
    delta: _WholeDecimal


class AdjustBonusDaysRequest(BaseModel):
    delta: int = Field(ge=-MAX_BONUS_DAYS, le=MAX_BONUS_DAYS)


class RedeemBonusDaysRequest(BaseModel):
    subscription_id: int
    days: int = Field(ge=1, le=MAX_BONUS_DAYS)


class BonusDaysTargetsResponse(ResponseModel):
    subscription_ids: list[int]


class RedeemBonusDaysResponse(ResponseModel):
    subscription_id: int
    expire_at: datetime
    bonus_days: int
    pending: bool


class InvitedUserResponse(ResponseModel):
    user: Optional[ReferralUserResponse]
    via: Optional[ReferralUserResponse]
    level: int = Field(validation_alias="depth")
    created_at: datetime
    reward_amounts: dict[ReferralRewardType, Decimal]


class OwnInvitedUserResponse(ResponseModel):
    name: Optional[str]
    level: int
    created_at: datetime
    reward_amounts: dict[ReferralRewardType, Decimal]


class OwnInvitedUserPageResponse(ResponseModel):
    items: list[OwnInvitedUserResponse]
    total: int


class InvitedUserPageResponse(ResponseModel):
    items: list[InvitedUserResponse]
    total: int


class AttachInvitedUserRequest(BaseModel):
    referred_id: int
    reassign: bool = False
    reward_invitee: bool = False
    reward_past_payments: bool = False


class AttachInvitedUserPreviewResponse(ResponseModel):
    has_referrer: bool
    current_referrer: Optional[ReferralUserResponse]
    invitee_reward_type: ReferralRewardType
    invitee_reward_amount: int
    past_paid_orders: int


class DetachInvitedUserRequest(BaseModel):
    reverse_rewards: bool = False


class DetachInvitedUserPreviewResponse(ResponseModel):
    bonus_days: int
    points: Decimal


class ReferralInviteResponse(ResponseModel):
    token: str
    expires_at: datetime


class ReferralInviteListResponse(ResponseModel):
    items: list[ReferralInviteResponse]
    total: int


class ReferralLinkStatusResponse(ResponseModel):
    # False only for a link the ONE_TIME mode won't honor; the PERMANENT mode answers True
    valid: bool

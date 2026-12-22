from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum, auto
from typing import Optional

from app.core.constants import DEFAULT_PAGE_SIZE, REMNASHOP_PREFIX, WEB_PREFIX, ZERO_AMOUNT
from app.core.dto import BaseDto, TimestampMixin
from app.core.enums import (
    AdLinkChannel,
    Locale,
    PurchaseChannel,
    RegistrationSource,
    Role,
    UpperStrEnum,
)
from app.core.security.permissions import Permission
from app.core.utils.http import describe_user_agent
from app.modules.blacklist import BlacklistKind, BlacklistOriginDto


class CabinetSignInMethod(UpperStrEnum):
    TELEGRAM = auto()
    EMAIL = auto()
    GOOGLE = auto()
    YANDEX = auto()
    # the site-review account, created from the dashboard
    REVIEW = auto()


class UserSort(StrEnum):
    CREATED_AT = "created_at"
    POINTS = "points"
    DISCOUNT = "discount"
    NAME = "name"
    CHANNELS = "channels"
    SUBSCRIPTIONS = "subscriptions"
    LAST_SEEN = "last_seen"


class DeletedFilter(StrEnum):
    EXCLUDE = "exclude"  # live users only, the default
    INCLUDE = "include"
    ONLY = "only"  # soft-deleted ones


class UserDto(BaseDto, TimestampMixin):
    telegram_id: Optional[int] = None
    username: Optional[str] = None
    email: Optional[str] = None
    login: Optional[str] = None
    password_hash: Optional[str] = None

    name: str
    role: Role = Role.USER
    language: Locale = Locale.EN

    is_blocked: bool = False
    is_trial_available: bool = True
    password_change_required: bool = False
    is_review_account: bool = False

    permission_grants: Optional[list[str]] = None
    permission_revokes: Optional[list[str]] = None
    ip_allowlist: Optional[list[str]] = None
    personal_discount: int = 0
    purchase_discount: int = 0
    personal_discount_promocode_id: Optional[int] = None
    purchase_discount_promocode_id: Optional[int] = None
    loyalty_discount: int = 0
    loyalty_excluded: bool = False
    markup_percent: int = 0
    marketing_opt_out: bool = False
    is_bot_blocked: bool = False
    email_undeliverable_at: Optional[datetime] = None

    referral_code: Optional[str] = None
    referral_code_reset_at: Optional[datetime] = None
    points: Decimal = ZERO_AMOUNT
    bonus_days: int = 0
    invitee_reward_points: int = 0
    invitee_reward_days: int = 0
    notifications_seen_at: Optional[datetime] = None
    notifications_cleared_at: Optional[datetime] = None
    notification_channels: Optional[dict[str, list[str]]] = None
    last_seen_at: Optional[datetime] = None
    last_seen_channel: Optional[PurchaseChannel] = None
    deleted_at: Optional[datetime] = None

    @property
    def is_privileged(self) -> bool:
        return self.role.includes(Role.ADMIN)

    @property
    def is_customer(self) -> bool:
        return self.role == Role.USER

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    @property
    def is_owner(self) -> bool:
        return self.role == Role.OWNER

    @property
    def is_system(self) -> bool:
        return self.role == Role.SYSTEM

    @property
    def log(self) -> str:
        return f"[{self.role}:{self.id}:{self.remna_name} ({self.name})]"

    @property
    def remna_name(self) -> str:
        if self.telegram_id is not None:
            return f"{REMNASHOP_PREFIX}{self.telegram_id}"
        return f"{REMNASHOP_PREFIX}{WEB_PREFIX}{self.id}"


class UserListItemDto(UserDto):
    active_subscriptions: int = 0
    limited_subscriptions: int = 0
    expired_subscriptions: int = 0


@dataclass(frozen=True, kw_only=True)
class CreateUserDto:
    name: str
    role: Role = Role.USER
    language: Locale = Locale.EN
    is_blocked: bool = False
    telegram_id: Optional[int] = None
    username: Optional[str] = None
    email: Optional[str] = None
    login: Optional[str] = None
    password_hash: Optional[str] = None
    password_change_required: bool = False
    permission_grants: Optional[list[str]] = None
    permission_revokes: Optional[list[str]] = None
    ip_allowlist: Optional[list[str]] = None
    is_review_account: bool = False


@dataclass(frozen=True, kw_only=True)
class UserLoyaltyStateDto:
    user_id: int
    discount: int
    excluded: bool


@dataclass(frozen=True, kw_only=True)
class UpdateUserDto:
    # None = leave unchanged.
    name: Optional[str] = None
    password_hash: Optional[str] = None
    password_change_required: Optional[bool] = None
    permission_grants: Optional[list[str]] = None
    permission_revokes: Optional[list[str]] = None
    ip_allowlist: Optional[list[str]] = None
    personal_discount: Optional[int] = None
    purchase_discount: Optional[int] = None
    # written together with its discount above, so any other writer clears it
    personal_discount_promocode_id: Optional[int] = None
    purchase_discount_promocode_id: Optional[int] = None
    is_trial_available: Optional[bool] = None
    loyalty_excluded: Optional[bool] = None
    markup_percent: Optional[int] = None
    language: Optional[Locale] = None


@dataclass(frozen=True, kw_only=True)
class PromoteAdminDto:
    login: str
    name: str
    password_hash: str
    password_change_required: bool


@dataclass(frozen=True, kw_only=True)
class SetUserDiscountDto:
    user_id: int
    client_ip: str
    personal_discount: Optional[int] = None
    purchase_discount: Optional[int] = None


@dataclass(frozen=True, kw_only=True)
class SetUserMarkupDto:
    user_id: int
    client_ip: str
    markup_percent: int


@dataclass(frozen=True, kw_only=True)
class BindTelegramDto:
    user_id: int
    telegram_id: int
    client_ip: str
    # the caller's own, kept when the change ends the account's sessions
    current_session_id: Optional[int] = None


@dataclass(frozen=True, kw_only=True)
class UnbindTelegramDto:
    user_id: int
    client_ip: str
    # the caller's own, kept when the change ends the account's sessions
    current_session_id: Optional[int] = None


@dataclass(frozen=True, kw_only=True)
class UserCountsDto:
    total: int
    new: int


@dataclass(frozen=True, kw_only=True)
class UserListStatsDto:
    total: int
    subscribed: int
    blocked: int
    # registrations within TOTAL_GROWTH_WINDOW
    total_growth: int
    # an expired subscription and nothing active or limited
    churned: int


@dataclass(frozen=True, kw_only=True)
class CreateAdminDto:
    login: str
    client_ip: str
    permission_grants: list[Permission] = field(default_factory=list)
    permission_revokes: list[Permission] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class DeleteAdminDto:
    user_id: int
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class DeleteUserDto:
    user_id: int
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class AdminListDto:
    admins: list[UserDto]
    # can still sign in once demoted (Telegram, email or OAuth): demoting clears the login
    customer_sign_in_ids: frozenset[int]


@dataclass(frozen=True, kw_only=True)
class AdminDetailDto:
    admin: UserDto
    can_sign_in_after_demote: bool


@dataclass(frozen=True, kw_only=True)
class DemoteAdminDto:
    user_id: int
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class GetUserListStatsDto:
    include_staff: bool = False


class BlacklistMatchOrigin(StrEnum):
    MANUAL = "manual"
    LISTS = "lists"


@dataclass(frozen=True, kw_only=True)
class UnblockBlacklistMatchesDto:
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class ListBlacklistMatchesDto:
    search: Optional[str] = None
    # unset = every origin
    origin: Optional[BlacklistMatchOrigin] = None
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, kw_only=True)
class BlacklistHitDto:
    kind: BlacklistKind
    value: str
    origins: list[BlacklistOriginDto] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class BlacklistMatchDto:
    user: UserDto
    hits: list[BlacklistHitDto] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class BlacklistMatchPageDto:
    items: list[BlacklistMatchDto]
    total: int
    all_total: int
    manual_total: int
    lists_total: int


@dataclass(frozen=True, kw_only=True)
class ListUsersDto:
    search: Optional[str] = None
    role: Optional[Role] = None
    is_blocked: Optional[bool] = None
    include_staff: bool = False
    created_from: Optional[datetime] = None
    created_to: Optional[datetime] = None
    has_discount: Optional[bool] = None
    has_subscription: Optional[bool] = None
    is_trial_available: Optional[bool] = None
    # blocked users whose telegram id/email is on that blacklist origin
    blocked_by: Optional[BlacklistMatchOrigin] = None
    deleted: DeletedFilter = DeletedFilter.EXCLUDE
    sort: UserSort = UserSort.CREATED_AT
    descending: bool = True
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, kw_only=True)
class PromoteToAdminDto:
    user_id: int
    client_ip: str
    login: Optional[str] = None


@dataclass(frozen=True, kw_only=True)
class FirstTouchDto:
    """What the cabinet's browser saw on the customer's first visit; unverified."""

    landing_url: Optional[str] = None
    referer: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    utm_content: Optional[str] = None
    utm_term: Optional[str] = None
    click_id: Optional[str] = None
    platform: Optional[str] = None


@dataclass(frozen=True, kw_only=True)
class RegistrationSnapshotDto:
    source: RegistrationSource
    start_payload: Optional[str] = None
    telegram_language_code: Optional[str] = None
    telegram_is_premium: Optional[bool] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    first_touch: Optional[FirstTouchDto] = None


class UserRegistrationDto(BaseDto):
    source: RegistrationSource
    start_payload: Optional[str] = None
    telegram_language_code: Optional[str] = None
    telegram_is_premium: Optional[bool] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    landing_url: Optional[str] = None
    referer: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    utm_content: Optional[str] = None
    utm_term: Optional[str] = None
    click_id: Optional[str] = None
    platform: Optional[str] = None
    created_at: datetime

    @property
    def browser(self) -> Optional[str]:
        return describe_user_agent(self.user_agent) if self.user_agent else None


@dataclass(frozen=True, kw_only=True)
class RegisterTelegramUserDto:
    telegram_id: int
    name: str
    username: Optional[str] = None
    language: Locale
    # True when `language` is the user's own active Telegram language, not the
    # deployment default; only then may it overwrite a stored one
    sync_language: bool = False
    # raw deep-link payloads; advertising and referrals resolve them
    ad_link_code: Optional[str] = None
    referral_code: Optional[str] = None
    channel: AdLinkChannel = AdLinkChannel.BOT
    snapshot: Optional[RegistrationSnapshotDto] = None
    # a message or button in the bot; a cabinet sign-in leaves it to the
    # cabinet's own requests
    seen_in_bot: bool = False


@dataclass(frozen=True, kw_only=True)
class RegisterCabinetUserDto:
    name: str
    language: Locale
    method: CabinetSignInMethod
    email: Optional[str] = None
    ad_link_code: Optional[str] = None
    referral_code: Optional[str] = None
    snapshot: Optional[RegistrationSnapshotDto] = None
    is_review_account: bool = False


@dataclass(frozen=True, kw_only=True)
class UpdateAdminDto:
    user_id: int
    client_ip: str
    # None means "field omitted, leave unchanged"; an explicit [] clears the overrides.
    permission_grants: Optional[list[Permission]] = None
    permission_revokes: Optional[list[Permission]] = None


@dataclass(frozen=True, kw_only=True)
class UpdateOwnProfileDto:
    name: Optional[str] = None
    current_password: Optional[str] = None
    new_password: Optional[str] = None
    language: Optional[Locale] = None
    # kept signed in when the password changes
    current_session_id: Optional[int] = None
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class UpdateSecuritySettingsDto:
    ip_allowlist: list[str]
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class SetBotBlockedDto:
    telegram_id: int
    blocked: bool


@dataclass(frozen=True, kw_only=True)
class SetMarketingOptOutDto:
    opted_out: bool


@dataclass(frozen=True, kw_only=True)
class AdminWithPasswordDto:
    admin: UserDto
    # shown once; None when a promoted user keeps the password they already had
    password: Optional[str]


@dataclass(frozen=True, kw_only=True)
class BlockUserDto:
    user_id: int
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class ResetBotMenuDto:
    user_id: int
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class ClearEmailUndeliverableDto:
    user_id: int
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class SetUserTrialAvailabilityDto:
    user_id: int
    is_trial_available: bool
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class UnblockUserDto:
    user_id: int
    client_ip: str


class UserBulkAction(StrEnum):
    DELETE = "delete"
    BLOCK = "block"
    UNBLOCK = "unblock"


@dataclass(frozen=True, kw_only=True)
class UserBulkFilterDto:
    search: Optional[str] = None
    is_blocked: Optional[bool] = None
    created_from: Optional[datetime] = None
    created_to: Optional[datetime] = None
    has_discount: Optional[bool] = None
    has_subscription: Optional[bool] = None
    is_trial_available: Optional[bool] = None
    blocked_by: Optional[BlacklistMatchOrigin] = None

    def is_empty(self) -> bool:
        return not self.search and all(
            value is None
            for value in (
                self.is_blocked,
                self.created_from,
                self.created_to,
                self.has_discount,
                self.has_subscription,
                self.is_trial_available,
                self.blocked_by,
            )
        )


@dataclass(frozen=True, kw_only=True)
class StartUserBulkJobDto:
    ids: Optional[list[int]] = None
    filter: Optional[UserBulkFilterDto] = None
    dry_run: bool = False
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class RunUserBulkLaneDto:
    job_id: str
    lane: int

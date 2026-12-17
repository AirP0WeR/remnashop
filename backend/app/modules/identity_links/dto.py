from dataclasses import dataclass, field
from enum import auto
from typing import Final, Literal, Optional

from app.core.enums import Locale, OAuthProvider, UpperStrEnum
from app.modules.cabinet_auth import TelegramProfileDto
from app.modules.oauth import CABINET_ONLY_PROVIDERS, OAuthProfile
from app.modules.users import UserDto


class IdentityKind(UpperStrEnum):
    TELEGRAM = auto()
    EMAIL = auto()
    GOOGLE = auto()
    YANDEX = auto()

    @classmethod
    def _missing_(cls, value: object) -> Optional["IdentityKind"]:
        # path params arrive lowercase ("telegram")
        return cls.__members__.get(value.upper()) if isinstance(value, str) else None


def identity_kind_for(provider: OAuthProvider) -> IdentityKind:
    return IdentityKind(provider.value)


# no dashboard sign-in behind them: the only methods staff change from the cabinet
STAFF_EDITABLE_KINDS: Final[frozenset[IdentityKind]] = frozenset(
    {IdentityKind.EMAIL, *(identity_kind_for(provider) for provider in CABINET_ONLY_PROVIDERS)}
)


def can_edit_identity(user: UserDto, kind: IdentityKind) -> bool:
    return not user.is_privileged or kind in STAFF_EDITABLE_KINDS


@dataclass(frozen=True, kw_only=True)
class IdentityClaimDto:
    # a sign-in just proven by the customer; only the field matching `kind` is set
    kind: IdentityKind
    telegram: Optional[TelegramProfileDto] = None
    email: Optional[str] = None
    oauth: Optional[OAuthProfile] = None


@dataclass(frozen=True, kw_only=True)
class IdentityDto:
    kind: IdentityKind
    linked: bool
    label: Optional[str]
    # staff: Telegram is the dashboard's
    editable: bool = True


class StaffLinkFlow(UpperStrEnum):
    # confirmed in the bot
    BOT = auto()
    # the dashboard's own Telegram sign-in
    OAUTH = auto()
    # a code sent to the address
    CODE = auto()
    # from the cabinet's profile: the provider returns to the cabinet's domain
    CABINET = auto()


@dataclass(frozen=True, kw_only=True)
class StaffIdentityDto:
    kind: IdentityKind
    linked: bool
    label: Optional[str]
    # None: not set up, an unlinked one can't be linked now
    link_flow: Optional[StaffLinkFlow]
    # signs into the dashboard, not only the cabinet
    dashboard_sign_in: bool


@dataclass(frozen=True, kw_only=True)
class StaffIdentitiesDto:
    items: list[StaffIdentityDto]
    # Google and Yandex are linked there: their redirect goes to the cabinet's domain
    cabinet_profile_url: Optional[str]


@dataclass(frozen=True, kw_only=True)
class MergePreviewDto:
    subscriptions: int
    transactions: int
    referrals: int
    identities: list[IdentityDto] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class LinkResultDto:
    status: Literal["linked", "already_linked", "merge_required"]
    merge_token: Optional[str] = None
    expires_in: Optional[int] = None
    other: Optional[MergePreviewDto] = None


@dataclass(frozen=True, kw_only=True)
class MergeTicketDto:
    user_id: int
    other_user_id: int
    claim: IdentityClaimDto


@dataclass(frozen=True, kw_only=True)
class UnlinkIdentityDto:
    kind: IdentityKind
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class UnlinkOwnEmailDto:
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class ConfirmMergeDto:
    token: str
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class RequestLinkEmailCodeDto:
    email: str
    locale: Locale


@dataclass(frozen=True, kw_only=True)
class VerifyLinkEmailCodeDto:
    email: str
    code: str
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class TelegramLinkSignInDto:
    token: str
    client_ip: str


@dataclass(frozen=True, kw_only=True)
class RequestTelegramLinkDto:
    # the bot asks to confirm and this tab polls; without it, the old /link/bot button
    confirm_in_bot: bool = False
    # a staff member's own Telegram, for the bot and notifications: no cabinet switch applies
    from_dashboard: bool = False


@dataclass(frozen=True, kw_only=True)
class TelegramLinkRequestDto:
    """What the bot shows before the Telegram account confirms a link."""

    user_id: int
    account: str
    # asked from the dashboard: a taken Telegram is refused there, never merged
    is_staff: bool


@dataclass(frozen=True, kw_only=True)
class CheckTelegramLinkDto:
    token: str
    client_ip: str
    from_dashboard: bool = False


@dataclass(frozen=True, kw_only=True)
class TelegramLinkCheckDto:
    # None while the bot hasn't been answered
    result: Optional[LinkResultDto] = None


@dataclass(frozen=True, kw_only=True)
class OAuthLinkCallbackDto:
    provider: OAuthProvider
    code: str
    state: str
    # the binding cookie set by the authorize step
    binding: Optional[str]
    client_ip: str

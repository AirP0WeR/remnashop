from dataclasses import dataclass, field
from typing import Optional

from app.core.enums import CaptchaProvider, Locale, OAuthProvider
from app.modules.users import FirstTouchDto


@dataclass(frozen=True, kw_only=True)
class CaptchaWidgetDto:
    provider: CaptchaProvider
    site_key: str


@dataclass(frozen=True, kw_only=True)
class CabinetMethodsDto:
    telegram_webapp: bool
    telegram_deeplink: bool
    email: bool
    oauth: list[OAuthProvider]
    allowed_email_domains: Optional[list[str]]
    captcha: Optional[CaptchaWidgetDto] = None
    # where the cabinet sends a browser when the Mini App is the only way in
    bot_username: Optional[str] = None
    email_required: bool = False


@dataclass(frozen=True, kw_only=True)
class InviteCodesDto:
    referral_code: Optional[str] = None
    ad_link_code: Optional[str] = None
    first_touch: Optional[FirstTouchDto] = None


@dataclass(frozen=True, kw_only=True)
class TelegramProfileDto:
    telegram_id: int
    name: str
    username: Optional[str]
    language: Optional[str]


@dataclass(frozen=True, kw_only=True)
class StartTicketDto:
    codes: InviteCodesDto
    # set when the cabinet asked to link Telegram to this account rather than sign in
    link_user_id: Optional[int] = None
    # hash of the cookie given to the browser that asked for a sign-in link
    binding_hash: Optional[str] = None
    # the bot asks to confirm and the cabinet tab that asked finishes it
    confirm_in_bot: bool = False
    # who asked to sign in, shown in the bot's confirm
    requester_ip: Optional[str] = None
    requester_device: Optional[str] = None


@dataclass(frozen=True, kw_only=True)
class BotAnswerDto:
    # None: a sign-in, not a link
    link_user_id: Optional[int]
    # None: the Telegram account declined
    profile: Optional[TelegramProfileDto]
    codes: InviteCodesDto = field(default_factory=InviteCodesDto)
    binding_hash: Optional[str] = None
    # declined by the bot itself: the Telegram belongs to another account
    taken: bool = False


@dataclass(frozen=True, kw_only=True)
class BotSignInRequestDto:
    ip: str
    # None: an unknown browser
    device: Optional[str]


@dataclass(frozen=True, kw_only=True)
class BotSignInGrantDto:
    profile: TelegramProfileDto
    codes: InviteCodesDto
    link_user_id: Optional[int] = None
    binding_hash: Optional[str] = None


@dataclass(frozen=True, kw_only=True)
class BotSignInLinkDto:
    url: str
    # the cabinet asked to link Telegram to an account, not to sign in
    is_link: bool


@dataclass(frozen=True, kw_only=True)
class TelegramWebAppDataDto:
    profile: TelegramProfileDto
    start_param: Optional[str]


@dataclass(frozen=True, kw_only=True)
class EmailCodeGrantDto:
    codes: InviteCodesDto
    locale: Locale
    # the mailbox the code was sent to: the entered address or its canonical owner's
    recipient: str


@dataclass(frozen=True, kw_only=True)
class DeeplinkTicketDto:
    bot_url: str
    token: str
    expires_in: int
    # the browser's half of a sign-in link; a link to an account needs none
    binding: Optional[str] = None

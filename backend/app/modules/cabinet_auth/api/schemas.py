from typing import Final, Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from app.core.constants import EMAIL_PATTERN
from app.core.dto import ResponseModel
from app.core.enums import CaptchaProvider, Locale, Role
from app.core.utils.validators import known_locale

_WEB_SCHEMES: Final[frozenset[str]] = frozenset({"http", "https"})


class CaptchaWidgetResponse(ResponseModel):
    provider: CaptchaProvider
    site_key: str


class CabinetMethodsResponse(ResponseModel):
    telegram_webapp: bool
    telegram_deeplink: bool
    email: bool
    oauth: list[str]
    allowed_email_domains: Optional[list[str]]
    captcha: Optional[CaptchaWidgetResponse]
    bot_username: Optional[str]
    email_required: bool

    @field_validator("oauth", mode="before")
    @classmethod
    def _lowercase(cls, value: list[object]) -> list[str]:
        return [str(provider).lower() for provider in value]


class CabinetAuthResponse(ResponseModel):
    access_token: str
    expires_in: int


class FirstTouchRequest(BaseModel):
    landing_url: Optional[str] = Field(None, max_length=512)
    referer: Optional[str] = Field(None, max_length=512)
    utm_source: Optional[str] = Field(None, max_length=128)
    utm_medium: Optional[str] = Field(None, max_length=128)
    utm_campaign: Optional[str] = Field(None, max_length=128)
    utm_content: Optional[str] = Field(None, max_length=128)
    utm_term: Optional[str] = Field(None, max_length=128)
    click_id: Optional[str] = Field(None, max_length=256)
    platform: Optional[str] = Field(None, max_length=32)

    @field_validator("landing_url", "referer")
    @classmethod
    def _web_url(cls, value: Optional[str]) -> Optional[str]:
        # dropped rather than refused: a bad hint must not fail the sign-in
        if value is not None and urlsplit(value).scheme not in _WEB_SCHEMES:
            return None
        return value


class TelegramWebAppLoginRequest(BaseModel):
    init_data: str = Field(max_length=4096)
    legal_locale: Optional[Locale] = None
    first_touch: Optional[FirstTouchRequest] = None

    _legal_locale = field_validator("legal_locale", mode="before")(known_locale)


class RequestEmailCodeRequest(BaseModel):
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)
    locale: Locale = Locale.EN
    ref: Optional[str] = Field(None, max_length=64)
    ad: Optional[str] = Field(None, max_length=64)
    first_touch: Optional[FirstTouchRequest] = None
    captcha_token: Optional[str] = Field(None, max_length=4096)


class BotSignInRequest(BaseModel):
    token: str = Field(max_length=128)
    legal_locale: Optional[Locale] = None

    _legal_locale = field_validator("legal_locale", mode="before")(known_locale)


class VerifyEmailCodeRequest(BaseModel):
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)
    code: str = Field(pattern=r"^\d{6}$")
    legal_locale: Optional[Locale] = None

    _legal_locale = field_validator("legal_locale", mode="before")(known_locale)


class ReviewSignInRequest(BaseModel):
    login: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    legal_locale: Optional[Locale] = None

    _legal_locale = field_validator("legal_locale", mode="before")(known_locale)


class InviteCodesRequest(BaseModel):
    ref: Optional[str] = Field(None, max_length=64)
    ad: Optional[str] = Field(None, max_length=64)
    first_touch: Optional[FirstTouchRequest] = None


class TelegramDeeplinkRequest(InviteCodesRequest):
    # the bot asks to confirm and this tab polls actions/check, instead of the bot sending a link
    confirm_in_bot: bool = False


class DeeplinkResponse(ResponseModel):
    bot_url: str
    # the start token the tab polls with when the bot confirms
    token: str
    expires_in: int


class BotSignInCheckRequest(BaseModel):
    token: str = Field(max_length=128)
    legal_locale: Optional[Locale] = None

    _legal_locale = field_validator("legal_locale", mode="before")(known_locale)


class BotSignInCheckResponse(ResponseModel):
    # null while the bot hasn't been answered
    session: Optional[CabinetAuthResponse] = None


class OAuthAuthorizeRequest(BaseModel):
    audience: Literal["dashboard", "cabinet"]
    ref: Optional[str] = Field(None, max_length=64)
    ad: Optional[str] = Field(None, max_length=64)
    first_touch: Optional[FirstTouchRequest] = None


class OAuthAuthorizeResponse(ResponseModel):
    url: str


class OAuthSignInResponse(ResponseModel):
    access_token: str
    expires_in: int
    id: int
    login: Optional[str]
    role: Role


class OAuthCallbackRequest(BaseModel):
    code: str = Field(max_length=2048)
    state: str = Field(max_length=256)
    legal_locale: Optional[Locale] = None

    _legal_locale = field_validator("legal_locale", mode="before")(known_locale)

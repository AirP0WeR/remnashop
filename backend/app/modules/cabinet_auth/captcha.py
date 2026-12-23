from typing import Any, Final, Optional

import httpx
from loguru import logger
from redis.asyncio import Redis

from app.core.enums import CaptchaMode, CaptchaProvider
from app.core.error_codes import ErrorCode
from app.core.exceptions import PermissionDeniedError
from app.modules.settings import CabinetAuthSettingsDto, surge_captcha_on

# both take the same form fields and answer {"success": bool, ...}
_VERIFY_URLS: Final[dict[CaptchaProvider, str]] = {
    CaptchaProvider.TURNSTILE: "https://challenges.cloudflare.com/turnstile/v0/siteverify",
    CaptchaProvider.HCAPTCHA: "https://api.hcaptcha.com/siteverify",
}
_TIMEOUT_S: Final[float] = 5.0
_TURNSTILE_ACTION: Final[str] = "login_email"
_TURNSTILE_MAX_LENGTH: Final[int] = 2048


async def captcha_required(cabinet: CabinetAuthSettingsDto, redis: Redis) -> bool:
    if not cabinet.captcha_enabled or not cabinet.is_captcha_configured:
        return False
    return cabinet.captcha_mode == CaptchaMode.ALWAYS or await surge_captcha_on(redis)


async def _siteverify(url: str, form: dict[str, str]) -> Any:
    async with httpx.AsyncClient(timeout=_TIMEOUT_S, follow_redirects=False) as client:
        response = await client.post(url, data=form)
    response.raise_for_status()
    return response.json()


def _passed(reply: Any, hostname: Optional[str], provider: CaptchaProvider) -> bool:
    if not isinstance(reply, dict) or reply.get("success") is not True:
        return False
    # solved on another site under the same keys doesn't count
    solved_on = reply.get("hostname")
    if provider == CaptchaProvider.TURNSTILE:
        # cabinets up to 1.3 render the widget without an action
        if reply.get("action") not in (None, "", _TURNSTILE_ACTION):
            return False
        return hostname is None or solved_on == hostname
    return hostname is None or solved_on is None or solved_on == hostname


async def verify_captcha(
    cabinet: CabinetAuthSettingsDto,
    redis: Redis,
    token: Optional[str],
    client_ip: Optional[str],
    hostname: Optional[str],
) -> None:
    if not await captcha_required(cabinet, redis) or cabinet.captcha_secret_key is None:
        return
    if cabinet.captcha_provider == CaptchaProvider.TURNSTILE and (
        not token or len(token) > _TURNSTILE_MAX_LENGTH or not token.strip()
    ):
        raise PermissionDeniedError("Captcha check failed", code=ErrorCode.CAPTCHA_FAILED)
    if token:
        form = {"secret": cabinet.captcha_secret_key.get_secret_value(), "response": token}
        if client_ip:
            form["remoteip"] = client_ip
        try:
            reply = await _siteverify(_VERIFY_URLS[cabinet.captcha_provider], form)
            if _passed(reply, hostname, cabinet.captcha_provider):
                return
            details = reply if isinstance(reply, dict) else {}
            logger.warning(
                f"Captcha rejected by '{cabinet.captcha_provider}': "
                f"error_codes={details.get('error-codes')!r}, "
                f"hostname={details.get('hostname')!r}, expected_hostname={hostname!r}, "
                f"action={details.get('action')!r}"
            )
        # an unreachable provider fails closed: the other sign-in methods don't depend on it
        except (httpx.HTTPError, ValueError) as error:
            logger.warning(f"Captcha check via '{cabinet.captcha_provider}' failed: {error!r}")
    raise PermissionDeniedError("Captcha check failed", code=ErrorCode.CAPTCHA_FAILED)

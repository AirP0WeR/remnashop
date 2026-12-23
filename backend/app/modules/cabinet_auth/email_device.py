import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Final, Optional

from fastapi import Response

from app.core.constants import REFRESH_COOKIE_PATH, TIME_1D
from app.core.utils.time import datetime_now
from app.modules.cabinet_auth.email_codes import email_key

EMAIL_DEVICE_COOKIE: Final[str] = "cabinet_email_device"
_TTL: Final[int] = TIME_1D * 180


def _sign(expires: str, email: str, secret: str) -> str:
    message = f"email-device:{expires}:{email_key(email)}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def issue_email_device(email: str, secret: str, now: Optional[datetime] = None) -> str:
    expires = str(int(((now or datetime_now()) + timedelta(seconds=_TTL)).timestamp()))
    return f"{expires}.{_sign(expires, email, secret)}"


def is_known_email_device(
    token: Optional[str], email: str, secret: str, now: Optional[datetime] = None
) -> bool:
    """Whether this browser has signed in by this very mailbox. Codes and limits of
    such browsers are kept apart, so a stranger's wrong guesses can't lock the owner out."""
    expires, _, signature = (token or "").partition(".")
    if not hmac.compare_digest(signature.encode(), _sign(expires, email, secret).encode()):
        return False
    return int(expires) > (now or datetime_now()).timestamp()


def set_email_device_cookie(response: Response, email: str, secret: str, secure: bool) -> None:
    response.set_cookie(
        EMAIL_DEVICE_COOKIE,
        issue_email_device(email, secret),
        max_age=_TTL,
        httponly=True,
        secure=secure,
        samesite="strict",
        path=REFRESH_COOKIE_PATH,
    )

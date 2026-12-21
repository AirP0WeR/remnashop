from typing import Final

from app.core.config import AppConfig
from app.core.utils.time import datetime_now
from app.modules.settings.dto import CabinetAuthSettingsDto, ReviewAccessDto
from app.modules.settings.repository import SettingsRepository
from app.modules.users import UserDto

_REVIEW_PATH: Final[str] = "/login/review"


def review_access_view(
    settings: CabinetAuthSettingsDto,
    config: AppConfig,
    account_exists: bool,
) -> ReviewAccessDto:
    cabinet_url = config.cabinet.url
    return ReviewAccessDto(
        # a deleted account signs nobody in, whatever the settings still hold
        enabled=account_exists and settings.is_review_access_active(datetime_now()),
        url=f"{cabinet_url}{_REVIEW_PATH}" if cabinet_url else None,
        login=settings.review_login,
        password=(
            settings.review_password.get_secret_value() if settings.review_password else None
        ),
        expires_at=settings.review_expires_at,
        recurring_consent=settings.review_recurring_consent,
    )


async def review_recurring_consent(settings_repository: SettingsRepository, user: UserDto) -> bool:
    """Whether this buyer is the site review account the owner let consent to auto-renewal."""
    if not user.is_review_account:
        return False
    return (await settings_repository.get_cabinet_auth_settings()).review_recurring_consent

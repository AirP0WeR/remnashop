from typing import Final

from app.core.config import AppConfig
from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.identity_links.dto import IdentityKind, StaffIdentitiesDto, StaffIdentityDto
from app.modules.identity_links.identities import build_identities
from app.modules.oauth import OAuthIdentityRepository
from app.modules.settings import SettingsRepository
from app.modules.users import UserDto

_CABINET_PROFILE_PATH: Final[str] = "/profile"


class ListStaffIdentitiesUseCase(UseCase[None, StaffIdentitiesDto, UserDto]):
    """The dashboard profile's view: what is linked, and what is set up to be linked."""

    required_permission = Permission.OWN_ACCOUNT_MANAGE

    def __init__(
        self,
        settings_repository: SettingsRepository,
        oauth_identity_repository: OAuthIdentityRepository,
        config: AppConfig,
        uow: UnitOfWork,
    ) -> None:
        self._settings_repository = settings_repository
        self._oauth_identity_repository = oauth_identity_repository
        self._config = config
        self._uow = uow

    async def _execute(self, user: UserDto, data: None) -> StaffIdentitiesDto:
        async with self._uow:
            cabinet = await self._settings_repository.get_cabinet_auth_settings()
            bot = await self._settings_repository.get_bot_settings()
            oauth = await self._settings_repository.get_oauth_settings()
            email = await self._settings_repository.get_email_settings()
            oauth_identities = await self._oauth_identity_repository.list_by_user(user.id)
        cabinet_url = self._config.cabinet.url
        can_connect = {
            IdentityKind.TELEGRAM: bot.is_configured,
            IdentityKind.EMAIL: cabinet.email_enabled and email.is_configured,
            IdentityKind.GOOGLE: bool(cabinet_url)
            and cabinet.google_enabled
            and oauth.is_google_configured,
            IdentityKind.YANDEX: bool(cabinet_url)
            and cabinet.yandex_enabled
            and oauth.is_yandex_configured,
        }
        return StaffIdentitiesDto(
            items=[
                StaffIdentityDto(
                    kind=identity.kind,
                    linked=identity.linked,
                    label=identity.label,
                    can_connect=can_connect[identity.kind],
                )
                for identity in build_identities(user, cabinet, oauth_identities)
                if identity.linked or can_connect[identity.kind]
            ],
            cabinet_profile_url=f"{cabinet_url}{_CABINET_PROFILE_PATH}" if cabinet_url else None,
        )

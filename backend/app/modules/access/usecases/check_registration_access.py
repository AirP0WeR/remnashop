from typing import Optional

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import AccessMode
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.access.dto import AccessDenial, CheckRegistrationAccessDto
from app.modules.advertising import AdLinkRepository
from app.modules.referrals import ReferralInvitations
from app.modules.settings import GetAccessSettingsUseCase
from app.modules.users import UserRepository


class CheckRegistrationAccessUseCase(UseCase[CheckRegistrationAccessDto, Optional[AccessDenial]]):
    # runs before the user exists; callable only via `.system`
    required_permission = None

    def __init__(
        self,
        get_access_settings_use_case: GetAccessSettingsUseCase,
        user_repository: UserRepository,
        ad_link_repository: AdLinkRepository,
        referral_invitations: ReferralInvitations,
        uow: UnitOfWork,
    ) -> None:
        self._get_access_settings_use_case = get_access_settings_use_case
        self._user_repository = user_repository
        self._ad_link_repository = ad_link_repository
        self._referral_invitations = referral_invitations
        self._uow = uow

    async def _execute(
        self, actor: Actor, data: CheckRegistrationAccessDto
    ) -> Optional[AccessDenial]:
        settings = await self._get_access_settings_use_case.system()
        if settings.mode is AccessMode.PUBLIC and settings.registration_enabled:
            return None

        async with self._uow:
            if data.telegram_id is not None:
                existing = await self._user_repository.find_by_telegram_id(data.telegram_id)
                if existing is not None:
                    return None
            if data.email is not None:
                if await self._user_repository.find_by_email(data.email) is not None:
                    return None

            if settings.mode is AccessMode.RESTRICTED:
                denial: Optional[AccessDenial] = AccessDenial.RESTRICTED
            elif not settings.registration_enabled:
                denial = AccessDenial.REGISTRATION_DISABLED
            elif not await self._is_invited(data):
                denial = AccessDenial.INVITE_ONLY
            else:
                denial = None

        if denial is not None:
            logger.info(f"Registration refused ({denial}) for telegram_id={data.telegram_id}")
        return denial

    async def _is_invited(self, data: CheckRegistrationAccessDto) -> bool:
        # a one-time link is checked here and spent at registration: two newcomers
        # on one link within that gap both get in, the second one unattached
        if data.referral_code and await self._referral_invitations.admits(
            data.referral_code, datetime_now()
        ):
            return True
        if data.ad_link_code:
            ad_link = await self._ad_link_repository.find_by_code(data.ad_link_code)
            if ad_link is not None and ad_link.is_active and ad_link.allows(data.channel):
                return True
        return False

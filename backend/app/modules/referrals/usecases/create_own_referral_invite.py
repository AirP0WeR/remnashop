from datetime import timedelta

from loguru import logger

from app.core.db.uow import UnitOfWork
from app.core.enums import ReferralLinkMode
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, NotFoundError
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.referrals.dto import ReferralInviteDto
from app.modules.referrals.invitations import generate_invite_token
from app.modules.referrals.invite_repository import ReferralInviteRepository
from app.modules.referrals.repository import ReferralRepository
from app.modules.users import UserDto, UserRepository


class CreateOwnReferralInviteUseCase(UseCase[None, ReferralInviteDto, UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        invite_repository: ReferralInviteRepository,
        referral_repository: ReferralRepository,
        user_repository: UserRepository,
        uow: UnitOfWork,
    ) -> None:
        self._invite_repository = invite_repository
        self._referral_repository = referral_repository
        self._user_repository = user_repository
        self._uow = uow

    async def _execute(self, actor: UserDto, data: None) -> ReferralInviteDto:
        async with self._uow:
            settings = await self._referral_repository.get_settings()
            if settings.link_mode is not ReferralLinkMode.ONE_TIME:
                raise ConflictError(
                    "One-time referral links are off", code=ErrorCode.REFERRAL_INVITES_DISABLED
                )
            # under the row lock: a double tap can't pass the limit twice
            if await self._user_repository.find_live_for_update(actor.id) is None:
                raise NotFoundError(f"User '{actor.id}' not found", code=ErrorCode.USER_NOT_FOUND)
            now = datetime_now()
            if (
                await self._invite_repository.count_live(actor.id, now)
                >= settings.invite_max_active
            ):
                raise ConflictError(
                    "Too many live referral links", code=ErrorCode.REFERRAL_INVITE_LIMIT
                )
            invite = await self._invite_repository.create(
                actor.id,
                generate_invite_token(),
                now + timedelta(hours=settings.invite_ttl_hours),
            )
        logger.info(f"{actor.log} Created referral link '{invite.id}'")
        return invite

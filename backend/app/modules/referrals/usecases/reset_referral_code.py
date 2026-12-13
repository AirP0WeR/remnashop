from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import ReferralLinkMode
from app.core.error_codes import ErrorCode
from app.core.exceptions import NotFoundError, ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.referrals.events import ReferralCodeResetEvent
from app.modules.referrals.repository import ReferralRepository
from app.modules.users import UserDto, UserRepository, assert_manageable, get_visible_target


class ResetReferralCodeUseCase(UseCase[int, UserDto]):
    required_permission = Permission.REFERRALS_CODE_RESET

    def __init__(
        self,
        user_repository: UserRepository,
        referral_repository: ReferralRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
    ) -> None:
        self._user_repository = user_repository
        self._referral_repository = referral_repository
        self._uow = uow
        self._event_publisher = event_publisher

    async def _execute(self, actor: Actor, data: int) -> UserDto:
        async with self._uow:
            target = await get_visible_target(self._user_repository, actor, data)
            assert_manageable(actor, target, allow_self=True)
            # a claimed one-time link is attached by the owner's code: it must stay put meanwhile
            if (
                await self._referral_repository.get_settings()
            ).link_mode is ReferralLinkMode.ONE_TIME:
                raise ValidationError(
                    "Referral code reset is disabled", code=ErrorCode.REFERRAL_RESET_DISABLED
                )
            updated = await self._user_repository.reset_referral_code(data)
            if updated is None:
                raise NotFoundError(f"User '{data}' not found", code=ErrorCode.USER_NOT_FOUND)
            await self._event_publisher.publish(ReferralCodeResetEvent(actor=actor, target=updated))

        logger.info(f"{actor.log} Reset referral code of user '{data}'")
        return updated

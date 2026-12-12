from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import ReferralLinkMode
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.referrals.invitations import ReferralInvitations
from app.modules.referrals.repository import ReferralRepository


class IsDeadReferralLinkUseCase(UseCase[str, bool]):
    """Whether a newcomer's `ref_` code is a link the ONE_TIME mode won't honor:
    spent, expired, unknown or a permanent code. Always False in the PERMANENT mode."""

    required_permission = None

    def __init__(
        self,
        referral_invitations: ReferralInvitations,
        referral_repository: ReferralRepository,
        uow: UnitOfWork,
    ) -> None:
        self._referral_invitations = referral_invitations
        self._referral_repository = referral_repository
        self._uow = uow

    async def _execute(self, actor: Actor, data: str) -> bool:
        async with self._uow:
            settings = await self._referral_repository.get_settings()
            if settings.link_mode is not ReferralLinkMode.ONE_TIME:
                return False
            return not await self._referral_invitations.admits(data, datetime_now())

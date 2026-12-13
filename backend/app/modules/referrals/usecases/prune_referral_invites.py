from datetime import timedelta
from typing import Final

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.referrals.invite_repository import ReferralInviteRepository

# spent links stay as the record of who came through whose link
_UNUSED_RETENTION_DAYS: Final[int] = 7


class PruneReferralInvitesUseCase(UseCase[None, None]):
    required_permission = None

    def __init__(self, invite_repository: ReferralInviteRepository, uow: UnitOfWork) -> None:
        self._invite_repository = invite_repository
        self._uow = uow

    async def _execute(self, actor: Actor, data: None) -> None:
        async with self._uow:
            deleted = await self._invite_repository.delete_unused_expired(
                datetime_now() - timedelta(days=_UNUSED_RETENTION_DAYS)
            )
        logger.info(f"Pruned {deleted} expired unused referral link(s)")

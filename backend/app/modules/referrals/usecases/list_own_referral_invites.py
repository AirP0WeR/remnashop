from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.referrals.dto import ReferralInviteDto
from app.modules.referrals.invite_repository import ReferralInviteRepository
from app.modules.users import UserDto


class ListOwnReferralInvitesUseCase(UseCase[None, list[ReferralInviteDto], UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(self, invite_repository: ReferralInviteRepository, uow: UnitOfWork) -> None:
        self._invite_repository = invite_repository
        self._uow = uow

    async def _execute(self, actor: UserDto, data: None) -> list[ReferralInviteDto]:
        async with self._uow:
            return await self._invite_repository.list_live(actor.id, datetime_now())

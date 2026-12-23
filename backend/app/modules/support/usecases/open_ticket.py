from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings import SettingsRepository
from app.modules.support.access import ticket_owner
from app.modules.support.dto import OpenTicketDto, TicketDto
from app.modules.support.repository import SupportRepository
from app.modules.users import UserDto, UserRepository, get_visible_target


class OpenTicketUseCase(UseCase[OpenTicketDto, TicketDto, UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        tickets: SupportRepository,
        settings: SettingsRepository,
        users: UserRepository,
        uow: UnitOfWork,
    ) -> None:
        self._tickets, self._settings, self._users, self._uow = tickets, settings, users, uow

    async def _execute(self, actor: UserDto, data: OpenTicketDto) -> TicketDto:
        async with self._uow:
            await ticket_owner(self._settings, actor, staff=False)
            # Serialize with account deletion and merge.
            await get_visible_target(self._users, actor, actor.id, for_update=True)
            return await self._tickets.create(actor.id, data)

from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings import SettingsRepository
from app.modules.support.access import ticket_owner
from app.modules.support.dto import TicketDto, TicketPageDto
from app.modules.support.repository import SupportRepository
from app.modules.users import UserDto


class ListOwnTicketsUseCase(UseCase[TicketPageDto, tuple[list[TicketDto], int], UserDto]):
    required_permission = Permission.PUBLIC
    staff = False

    def __init__(
        self, tickets: SupportRepository, settings: SettingsRepository, uow: UnitOfWork
    ) -> None:
        self._tickets, self._settings, self._uow = tickets, settings, uow

    async def _execute(self, actor: UserDto, data: TicketPageDto) -> tuple[list[TicketDto], int]:
        async with self._uow:
            owner = await ticket_owner(self._settings, actor, staff=self.staff)
            return await self._tickets.list_tickets(owner, data)


class ListTicketsUseCase(ListOwnTicketsUseCase):
    required_permission = Permission.SUPPORT_TICKETS_VIEW
    staff = True

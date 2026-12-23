from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings import SettingsRepository
from app.modules.support.access import ticket_owner
from app.modules.support.dto import ConversationDto, ReadTicketDto
from app.modules.support.repository import SupportRepository
from app.modules.users import UserDto


class ReadOwnTicketUseCase(UseCase[ReadTicketDto, ConversationDto, UserDto]):
    required_permission = Permission.PUBLIC
    staff = False

    def __init__(
        self, tickets: SupportRepository, settings: SettingsRepository, uow: UnitOfWork
    ) -> None:
        self._tickets, self._settings, self._uow = tickets, settings, uow

    async def _execute(self, actor: UserDto, data: ReadTicketDto) -> ConversationDto:
        async with self._uow:
            owner = await ticket_owner(self._settings, actor, staff=self.staff)
            ticket = await self._tickets.get_by_id(data.ticket_id, owner)
            items, total = await self._tickets.messages(data)
            return ConversationDto(ticket=ticket, items=items, total=total)


class ReadTicketUseCase(ReadOwnTicketUseCase):
    required_permission = Permission.SUPPORT_TICKETS_DETAIL_VIEW
    staff = True

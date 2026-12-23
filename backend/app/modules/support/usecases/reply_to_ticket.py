from app.core.db.uow import UnitOfWork
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings import SettingsRepository
from app.modules.support.access import require_open, ticket_owner
from app.modules.support.dto import ReplyDto
from app.modules.support.events import SupportTicketChangedEvent
from app.modules.support.repository import SupportRepository
from app.modules.users import UserDto


class ReplyToOwnTicketUseCase(UseCase[ReplyDto, None, UserDto]):
    required_permission = Permission.PUBLIC
    staff = False

    def __init__(
        self,
        tickets: SupportRepository,
        settings: SettingsRepository,
        uow: UnitOfWork,
        publisher: EventPublisher,
    ) -> None:
        self._tickets, self._settings, self._uow = tickets, settings, uow
        self._publisher = publisher

    async def _execute(self, actor: UserDto, data: ReplyDto) -> None:
        async with self._uow:
            owner = await ticket_owner(self._settings, actor, staff=self.staff)
            ticket = await self._tickets.get_by_id(data.ticket_id, owner, lock=True)
            require_open(ticket)
            await self._tickets.reply(ticket.id, data.body, staff=self.staff)
            if self.staff:
                await self._publisher.publish(
                    SupportTicketChangedEvent(actor=actor, ticket_id=ticket.id, action="reply")
                )


class ReplyToTicketUseCase(ReplyToOwnTicketUseCase):
    required_permission = Permission.SUPPORT_TICKETS_REPLY
    staff = True

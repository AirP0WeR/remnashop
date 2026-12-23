from app.core.db.uow import UnitOfWork
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.support.events import SupportTicketChangedEvent
from app.modules.support.repository import SupportRepository
from app.modules.users import UserDto


class CloseTicketUseCase(UseCase[int, None, UserDto]):
    required_permission = Permission.SUPPORT_TICKETS_CLOSE

    def __init__(
        self, tickets: SupportRepository, publisher: EventPublisher, uow: UnitOfWork
    ) -> None:
        self._tickets, self._publisher, self._uow = tickets, publisher, uow

    async def _execute(self, actor: UserDto, data: int) -> None:
        async with self._uow:
            ticket = await self._tickets.get_by_id(data, None, lock=True)
            if ticket.closed:
                return
            await self._tickets.close(data)
            await self._publisher.publish(
                SupportTicketChangedEvent(actor=actor, ticket_id=data, action="close")
            )

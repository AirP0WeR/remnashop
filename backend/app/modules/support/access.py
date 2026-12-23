from typing import Optional

from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, PermissionDeniedError
from app.modules.settings import SettingsRepository
from app.modules.support.dto import TicketDto
from app.modules.users import UserDto


async def ticket_owner(
    settings: SettingsRepository, actor: UserDto, *, staff: bool
) -> Optional[int]:
    if staff:
        return None
    if not (await settings.get_shop_settings()).support_tickets_enabled:
        raise PermissionDeniedError(
            "Support tickets are disabled", code=ErrorCode.SUPPORT_TICKETS_DISABLED
        )
    return actor.id


def require_open(ticket: TicketDto) -> None:
    if ticket.closed:
        raise ConflictError("Ticket already closed", code=ErrorCode.SUPPORT_TICKET_CLOSED)

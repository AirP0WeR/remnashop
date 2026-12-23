from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.api.dependencies.admin import require_admin_user
from app.api.errors import error_responses
from app.core.constants import DEFAULT_PAGE_SIZE, INT32_MAX, MAX_PAGE_SIZE
from app.modules.support.api.schemas import (
    SupportConversationResponse,
    SupportReplyRequest,
    SupportTicketPageResponse,
    SupportTicketResponse,
)
from app.modules.support.dto import ReadTicketDto, ReplyDto, TicketPageDto
from app.modules.support.usecases import (
    CloseTicketUseCase,
    ListTicketsUseCase,
    ReadTicketUseCase,
    ReplyToTicketUseCase,
)
from app.modules.users import UserDto

router = APIRouter(prefix="/support/tickets", tags=["support"])


@router.get("", response_model=SupportTicketPageResponse)
@inject
async def list_support_tickets(
    use_case: FromDishka[ListTicketsUseCase],
    actor: UserDto = Depends(require_admin_user),
    page: int = Query(1, ge=1, le=INT32_MAX),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
) -> SupportTicketPageResponse:
    items, total = await use_case(actor, TicketPageDto(page=page, page_size=page_size))
    return SupportTicketPageResponse(
        items=[SupportTicketResponse.model_validate(i, from_attributes=True) for i in items],
        total=total,
    )


@router.get(
    "/{ticket_id:int}", response_model=SupportConversationResponse, responses=error_responses(404)
)
@inject
async def read_support_ticket(
    use_case: FromDishka[ReadTicketUseCase],
    ticket_id: int = Path(ge=1, le=INT32_MAX),
    actor: UserDto = Depends(require_admin_user),
    page: int = Query(1, ge=1, le=INT32_MAX),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
) -> SupportConversationResponse:
    result = await use_case(
        actor, ReadTicketDto(ticket_id=ticket_id, page=page, page_size=page_size)
    )
    return SupportConversationResponse.model_validate(result, from_attributes=True)


@router.post(
    "/{ticket_id:int}/messages",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=error_responses(404, 409),
)
@inject
async def reply_to_support_ticket(
    body: SupportReplyRequest,
    use_case: FromDishka[ReplyToTicketUseCase],
    ticket_id: int = Path(ge=1, le=INT32_MAX),
    actor: UserDto = Depends(require_admin_user),
) -> None:
    await use_case(actor, ReplyDto(ticket_id=ticket_id, body=body.body))


@router.post(
    "/{ticket_id:int}/actions/close",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=error_responses(404),
)
@inject
async def close_support_ticket(
    use_case: FromDishka[CloseTicketUseCase],
    ticket_id: int = Path(ge=1, le=INT32_MAX),
    actor: UserDto = Depends(require_admin_user),
) -> None:
    await use_case(actor, ticket_id)

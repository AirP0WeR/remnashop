from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.api.dependencies.public import get_cabinet_customer
from app.api.dependencies.rate_limit import user_rate_limit
from app.api.errors import error_responses
from app.core.constants import DEFAULT_PAGE_SIZE, INT32_MAX, MAX_PAGE_SIZE
from app.modules.support.api.schemas import (
    OpenSupportTicketRequest,
    SupportConversationResponse,
    SupportReplyRequest,
    SupportTicketPageResponse,
    SupportTicketResponse,
)
from app.modules.support.dto import OpenTicketDto, ReadTicketDto, ReplyDto, TicketPageDto
from app.modules.support.usecases import (
    ListOwnTicketsUseCase,
    OpenTicketUseCase,
    ReadOwnTicketUseCase,
    ReplyToOwnTicketUseCase,
)
from app.modules.users import UserDto

router = APIRouter(prefix="/support/tickets/me", tags=["support"])

write_limit = Depends(user_rate_limit(key="support_write", limit=8, window_seconds=60))


@router.post(
    "",
    response_model=SupportTicketResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(404),
    dependencies=[write_limit],
)
@inject
async def open_support_ticket(
    body: OpenSupportTicketRequest,
    use_case: FromDishka[OpenTicketUseCase],
    actor: UserDto = Depends(get_cabinet_customer),
) -> SupportTicketResponse:
    result = await use_case(actor, OpenTicketDto(subject=body.subject, body=body.body))
    return SupportTicketResponse.model_validate(result, from_attributes=True)


@router.get("", response_model=SupportTicketPageResponse)
@inject
async def list_own_support_tickets(
    use_case: FromDishka[ListOwnTicketsUseCase],
    actor: UserDto = Depends(get_cabinet_customer),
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
async def read_own_support_ticket(
    use_case: FromDishka[ReadOwnTicketUseCase],
    ticket_id: int = Path(ge=1, le=INT32_MAX),
    actor: UserDto = Depends(get_cabinet_customer),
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
    dependencies=[write_limit],
)
@inject
async def reply_to_own_support_ticket(
    body: SupportReplyRequest,
    use_case: FromDishka[ReplyToOwnTicketUseCase],
    ticket_id: int = Path(ge=1, le=INT32_MAX),
    actor: UserDto = Depends(get_cabinet_customer),
) -> None:
    await use_case(actor, ReplyDto(ticket_id=ticket_id, body=body.body))

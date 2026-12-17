from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Depends, Request, status

from app.api.dependencies.admin import require_admin_user
from app.api.dependencies.rate_limit import FailureLimit, failure_rate_limit, rate_limit
from app.api.errors import error_responses
from app.core.constants import TIME_1M
from app.core.exceptions import AppError
from app.core.utils.http import resolve_client_ip
from app.modules.cabinet_auth import BOT_SIGNIN_FAILURES, EMAIL_VERIFY_FAILURES
from app.modules.identity_links.api.errors import as_input_error
from app.modules.identity_links.api.schemas import (
    LinkDeeplinkResponse,
    LinkEmailCodeRequest,
    LinkEmailVerifyRequest,
    LinkResultResponse,
    LinkTelegramCheckRequest,
    LinkTelegramCheckResponse,
    StaffIdentitiesResponse,
    StaffIdentityResponse,
)
from app.modules.identity_links.dto import (
    CheckTelegramLinkDto,
    RequestLinkEmailCodeDto,
    RequestTelegramLinkDto,
    UnlinkOwnEmailDto,
    VerifyLinkEmailCodeDto,
)
from app.modules.identity_links.usecases import (
    CheckTelegramLinkUseCase,
    ListStaffIdentitiesUseCase,
    RequestLinkEmailCodeUseCase,
    RequestTelegramLinkUseCase,
    UnlinkOwnEmailUseCase,
    VerifyLinkEmailCodeUseCase,
)
from app.modules.users import UserDto

# the cabinet's link flows for a staff member's own account, from a dashboard session
router = APIRouter(prefix="/auth/identities", tags=["auth"])


@router.get("", response_model=StaffIdentitiesResponse)
@inject
async def list_staff_identities(
    use_case: FromDishka[ListStaffIdentitiesUseCase],
    actor: UserDto = Depends(require_admin_user),
) -> StaffIdentitiesResponse:
    result = await use_case(actor)
    return StaffIdentitiesResponse(
        items=[
            StaffIdentityResponse.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        total=len(result.items),
        cabinet_profile_url=result.cabinet_profile_url,
    )


@router.post(
    "/email/code",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        Depends(rate_limit(key="staff_link_email_code", limit=30, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 409),
)
@inject
async def request_staff_email_code(
    body: LinkEmailCodeRequest,
    use_case: FromDishka[RequestLinkEmailCodeUseCase],
    actor: UserDto = Depends(require_admin_user),
) -> None:
    try:
        await use_case(actor, RequestLinkEmailCodeDto(email=body.email, locale=body.locale))
    except AppError as error:
        raise as_input_error(error) from error


@router.post(
    "/email/verify",
    response_model=LinkResultResponse,
    responses=error_responses(400, 404, 409),
)
@inject
async def verify_staff_email_code(
    body: LinkEmailVerifyRequest,
    request: Request,
    use_case: FromDishka[VerifyLinkEmailCodeUseCase],
    actor: UserDto = Depends(require_admin_user),
    guard: FailureLimit = Depends(
        failure_rate_limit(key="staff_link_email_verify_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> LinkResultResponse:
    try:
        result = await use_case(
            actor,
            VerifyLinkEmailCodeDto(
                email=body.email, code=body.code, client_ip=resolve_client_ip(request)
            ),
        )
    except AppError as error:
        if error.code in EMAIL_VERIFY_FAILURES:
            await guard.record_failure()
        raise as_input_error(error) from error
    return LinkResultResponse.model_validate(result, from_attributes=True)


@router.delete("/email", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(404))
@inject
async def unlink_staff_email(
    request: Request,
    use_case: FromDishka[UnlinkOwnEmailUseCase],
    actor: UserDto = Depends(require_admin_user),
) -> None:
    await use_case(actor, UnlinkOwnEmailDto(client_ip=resolve_client_ip(request)))


@router.post(
    "/telegram/deeplink",
    response_model=LinkDeeplinkResponse,
    dependencies=[
        Depends(rate_limit(key="staff_link_telegram_deeplink", limit=20, window_seconds=TIME_1M))
    ],
    responses=error_responses(400),
)
@inject
async def request_staff_telegram_link(
    use_case: FromDishka[RequestTelegramLinkUseCase],
    actor: UserDto = Depends(require_admin_user),
) -> LinkDeeplinkResponse:
    try:
        ticket = await use_case(
            actor, RequestTelegramLinkDto(confirm_in_bot=True, from_dashboard=True)
        )
    except AppError as error:
        raise as_input_error(error) from error
    return LinkDeeplinkResponse.model_validate(ticket, from_attributes=True)


@router.post(
    "/telegram/actions/check",
    response_model=LinkTelegramCheckResponse,
    dependencies=[
        Depends(rate_limit(key="staff_link_telegram_check", limit=60, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 404, 409),
)
@inject
async def check_staff_telegram_link(
    body: LinkTelegramCheckRequest,
    request: Request,
    use_case: FromDishka[CheckTelegramLinkUseCase],
    actor: UserDto = Depends(require_admin_user),
    guard: FailureLimit = Depends(
        failure_rate_limit(key="staff_link_telegram_check_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> LinkTelegramCheckResponse:
    try:
        result = await use_case(
            actor,
            CheckTelegramLinkDto(
                token=body.token, client_ip=resolve_client_ip(request), from_dashboard=True
            ),
        )
    except AppError as error:
        if error.code in BOT_SIGNIN_FAILURES:
            await guard.record_failure()
        raise as_input_error(error) from error
    return LinkTelegramCheckResponse.model_validate(result, from_attributes=True)

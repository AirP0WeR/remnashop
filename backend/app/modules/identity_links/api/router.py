from typing import Final, Optional, Union

from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse

from app.api.dependencies.public import (
    get_cabinet_customer,
    get_cabinet_user,
    get_linkable_cabinet_user,
)
from app.api.dependencies.rate_limit import FailureLimit, failure_rate_limit, rate_limit
from app.api.errors import error_responses, status_for
from app.core.config import AppConfig
from app.core.constants import API_V1, TIME_1M
from app.core.enums import OAuthProvider, SessionAudience
from app.core.exceptions import AppError, AuthenticationError, ValidationError
from app.core.utils.http import resolve_client_ip
from app.modules.auth import (
    OAUTH_BINDING_COOKIE,
    clear_oauth_binding_cookie,
    set_oauth_binding_cookie,
)
from app.modules.cabinet_auth import (
    BOT_SIGNIN_FAILURES,
    EMAIL_VERIFY_FAILURES,
    OAUTH_CALLBACK_FAILURES,
)
from app.modules.identity_links.api.schemas import (
    IdentitiesResponse,
    IdentityResponse,
    LinkDeeplinkResponse,
    LinkEmailCodeRequest,
    LinkEmailVerifyRequest,
    LinkOAuthAuthorizeResponse,
    LinkOAuthCallbackRequest,
    LinkResultResponse,
    LinkTelegramCheckRequest,
    LinkTelegramCheckResponse,
    LinkTelegramDeeplinkRequest,
    LinkTelegramSignInRequest,
    MergeRequest,
)
from app.modules.identity_links.dto import (
    CheckTelegramLinkDto,
    ConfirmMergeDto,
    IdentityKind,
    OAuthLinkCallbackDto,
    RequestLinkEmailCodeDto,
    RequestTelegramLinkDto,
    TelegramLinkSignInDto,
    UnlinkIdentityDto,
    VerifyLinkEmailCodeDto,
)
from app.modules.identity_links.usecases import (
    CheckTelegramLinkUseCase,
    ConfirmMergeUseCase,
    ListIdentitiesUseCase,
    OAuthLinkAuthorizeUseCase,
    OAuthLinkCallbackUseCase,
    RequestLinkEmailCodeUseCase,
    RequestTelegramLinkUseCase,
    TelegramLinkSignInUseCase,
    UnlinkIdentityUseCase,
    VerifyLinkEmailCodeUseCase,
)
from app.modules.users import CurrentUserResponse, UserDto, to_current_user_response

# the sign-in binding cookie lives under /auth; the link one under its own routes
_OAUTH_BINDING_PATH: Final[str] = f"{API_V1}/users/me/identities/oauth"

router = APIRouter(prefix="/users/me", tags=["identities"])


def _as_input_error(error: AppError) -> AppError:
    # the session is live here: a 401 would make the cabinet refresh, replay a
    # spent code or state, then sign the customer out
    if isinstance(error, AuthenticationError):
        return ValidationError(str(error), code=error.code)
    return error


@router.get("/identities", response_model=IdentitiesResponse, responses=error_responses(403))
@inject
async def list_identities(
    use_case: FromDishka[ListIdentitiesUseCase],
    user: UserDto = Depends(get_cabinet_user),
) -> IdentitiesResponse:
    items = await use_case(user)
    return IdentitiesResponse(
        items=[IdentityResponse.model_validate(item, from_attributes=True) for item in items],
        total=len(items),
    )


@router.delete(
    "/identities/{kind}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(403, 409),
)
@inject
async def unlink_identity(
    kind: IdentityKind,
    request: Request,
    use_case: FromDishka[UnlinkIdentityUseCase],
    user: UserDto = Depends(get_cabinet_user),
) -> None:
    await use_case(user, UnlinkIdentityDto(kind=kind, client_ip=resolve_client_ip(request)))


@router.post(
    "/merge",
    response_model=CurrentUserResponse,
    dependencies=[Depends(rate_limit(key="cabinet_merge", limit=10, window_seconds=TIME_1M))],
    responses=error_responses(403, 409),
)
@inject
async def confirm_merge(
    body: MergeRequest,
    request: Request,
    use_case: FromDishka[ConfirmMergeUseCase],
    user: UserDto = Depends(get_cabinet_customer),
) -> CurrentUserResponse:
    merged = await use_case(
        user, ConfirmMergeDto(token=body.merge_token, client_ip=resolve_client_ip(request))
    )
    return to_current_user_response(merged)


@router.post(
    "/identities/email/code",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        Depends(rate_limit(key="cabinet_link_email_code", limit=30, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 403),
)
@inject
async def request_link_email_code(
    body: LinkEmailCodeRequest,
    use_case: FromDishka[RequestLinkEmailCodeUseCase],
    user: UserDto = Depends(get_linkable_cabinet_user),
) -> None:
    try:
        await use_case(user, RequestLinkEmailCodeDto(email=body.email, locale=body.locale))
    except AppError as error:
        raise _as_input_error(error) from error


@router.post(
    "/identities/email/verify",
    response_model=LinkResultResponse,
    responses=error_responses(400, 403, 409),
)
@inject
async def verify_link_email_code(
    body: LinkEmailVerifyRequest,
    request: Request,
    use_case: FromDishka[VerifyLinkEmailCodeUseCase],
    user: UserDto = Depends(get_linkable_cabinet_user),
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_link_email_verify_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> LinkResultResponse:
    try:
        result = await use_case(
            user,
            VerifyLinkEmailCodeDto(
                email=body.email, code=body.code, client_ip=resolve_client_ip(request)
            ),
        )
    except AppError as error:
        if error.code in EMAIL_VERIFY_FAILURES:
            await guard.record_failure()
        raise _as_input_error(error) from error
    return LinkResultResponse.model_validate(result, from_attributes=True)


@router.post(
    "/identities/telegram/deeplink",
    response_model=LinkDeeplinkResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_link_telegram_deeplink", limit=20, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 403),
)
@inject
async def request_telegram_link(
    use_case: FromDishka[RequestTelegramLinkUseCase],
    body: Optional[LinkTelegramDeeplinkRequest] = None,
    user: UserDto = Depends(get_cabinet_customer),
) -> LinkDeeplinkResponse:
    try:
        ticket = await use_case(
            user,
            RequestTelegramLinkDto(confirm_in_bot=body is not None and body.confirm_in_bot),
        )
    except AppError as error:
        raise _as_input_error(error) from error
    return LinkDeeplinkResponse.model_validate(ticket, from_attributes=True)


@router.post(
    "/identities/telegram/actions/check",
    response_model=LinkTelegramCheckResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_link_telegram_check", limit=60, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 403, 404, 409),
)
@inject
async def check_telegram_link(
    body: LinkTelegramCheckRequest,
    request: Request,
    use_case: FromDishka[CheckTelegramLinkUseCase],
    user: UserDto = Depends(get_cabinet_customer),
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_link_telegram_check_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> LinkTelegramCheckResponse:
    try:
        result = await use_case(
            user, CheckTelegramLinkDto(token=body.token, client_ip=resolve_client_ip(request))
        )
    except AppError as error:
        if error.code in BOT_SIGNIN_FAILURES:
            await guard.record_failure()
        raise _as_input_error(error) from error
    return LinkTelegramCheckResponse.model_validate(result, from_attributes=True)


@router.post(
    "/identities/telegram/signin",
    response_model=LinkResultResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_link_telegram_signin", limit=20, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 403, 409),
)
@inject
async def telegram_link_signin(
    body: LinkTelegramSignInRequest,
    request: Request,
    use_case: FromDishka[TelegramLinkSignInUseCase],
    user: UserDto = Depends(get_cabinet_customer),
    guard: FailureLimit = Depends(
        failure_rate_limit(
            key="cabinet_link_telegram_signin_fail", limit=20, window_seconds=TIME_1M
        )
    ),
) -> LinkResultResponse:
    try:
        result = await use_case(
            user, TelegramLinkSignInDto(token=body.token, client_ip=resolve_client_ip(request))
        )
    except AppError as error:
        if error.code in BOT_SIGNIN_FAILURES:
            await guard.record_failure()
        raise _as_input_error(error) from error
    return LinkResultResponse.model_validate(result, from_attributes=True)


@router.post(
    "/identities/oauth/{provider}/authorize",
    response_model=LinkOAuthAuthorizeResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_link_oauth_authorize", limit=30, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 403),
)
@inject
async def oauth_link_authorize(
    provider: OAuthProvider,
    response: Response,
    use_case: FromDishka[OAuthLinkAuthorizeUseCase],
    config: FromDishka[AppConfig],
    user: UserDto = Depends(get_cabinet_user),
) -> LinkOAuthAuthorizeResponse:
    try:
        url, binding = await use_case(user, provider)
    except AppError as error:
        raise _as_input_error(error) from error
    set_oauth_binding_cookie(
        response, binding, config.secure_cookies, SessionAudience.CABINET, _OAUTH_BINDING_PATH
    )
    return LinkOAuthAuthorizeResponse(url=url)


@router.post(
    "/identities/oauth/{provider}/callback",
    response_model=LinkResultResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_link_oauth_callback", limit=30, window_seconds=TIME_1M))
    ],
    responses=error_responses(400, 403, 409),
)
@inject
async def oauth_link_callback(
    provider: OAuthProvider,
    body: LinkOAuthCallbackRequest,
    request: Request,
    response: Response,
    use_case: FromDishka[OAuthLinkCallbackUseCase],
    user: UserDto = Depends(get_cabinet_user),
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_link_oauth_callback_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> Union[LinkResultResponse, JSONResponse]:
    try:
        result = await use_case(
            user,
            OAuthLinkCallbackDto(
                provider=provider,
                code=body.code,
                state=body.state,
                binding=request.cookies.get(OAUTH_BINDING_COOKIE),
                client_ip=resolve_client_ip(request),
            ),
        )
    except AppError as error:
        if error.code in OAUTH_CALLBACK_FAILURES:
            await guard.record_failure()
        # the state is single-use, so the binding is dead on any failure
        error = _as_input_error(error)
        error_response = JSONResponse(
            status_code=status_for(error), content={"detail": str(error), "code": error.code.value}
        )
        clear_oauth_binding_cookie(error_response, _OAUTH_BINDING_PATH)
        return error_response
    clear_oauth_binding_cookie(response, _OAUTH_BINDING_PATH)
    return LinkResultResponse.model_validate(result, from_attributes=True)

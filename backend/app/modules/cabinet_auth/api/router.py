from typing import Optional, Union

from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse

from app.api.dependencies.public import (
    AuthContext,
    forbid_cabinet_proxy,
    get_auth_context,
    get_current_session_id,
    get_current_user,
)
from app.api.dependencies.rate_limit import (
    FailureLimit,
    failure_rate_limit,
    rate_limit,
)
from app.api.errors import error_responses, status_for
from app.core.config import AppConfig
from app.core.constants import TIME_1M, TTL_15M
from app.core.enums import OAuthProvider, SessionAudience
from app.core.exceptions import AppError, AuthenticationError, ValidationError
from app.core.utils.http import resolve_client_ip
from app.modules.auth import (
    DEEPLINK_BINDING_COOKIE,
    OAUTH_BINDING_COOKIE,
    RevokeOtherCabinetSessionsUseCase,
    RevokeOtherSessionsDto,
    RevokeOtherSessionsUseCase,
    clear_oauth_binding_cookie,
    set_audience_cookies,
    set_oauth_binding_cookie,
)
from app.modules.cabinet_auth.api.schemas import (
    BotSignInCheckRequest,
    BotSignInCheckResponse,
    BotSignInRequest,
    CabinetAuthResponse,
    CabinetMethodsResponse,
    DeeplinkResponse,
    FirstTouchRequest,
    OAuthAuthorizeRequest,
    OAuthAuthorizeResponse,
    OAuthCallbackRequest,
    OAuthSignInResponse,
    RequestEmailCodeRequest,
    ReviewSignInRequest,
    TelegramDeeplinkRequest,
    TelegramWebAppLoginRequest,
    VerifyEmailCodeRequest,
)
from app.modules.cabinet_auth.attempts import (
    BOT_SIGNIN_FAILURES,
    EMAIL_VERIFY_FAILURES,
    OAUTH_CALLBACK_FAILURES,
    TELEGRAM_FAILURES,
)
from app.modules.cabinet_auth.dto import InviteCodesDto
from app.modules.cabinet_auth.email_device import EMAIL_DEVICE_COOKIE, set_email_device_cookie
from app.modules.cabinet_auth.usecases import (
    BotSignInUseCase,
    CabinetOAuthAuthorizeUseCase,
    CabinetOAuthCallbackUseCase,
    CheckBotSignInUseCase,
    GetCabinetMethodsUseCase,
    RequestDeeplinkUseCase,
    RequestEmailCodeUseCase,
    ReviewSignInUseCase,
    TelegramWebAppLoginUseCase,
    VerifyEmailCodeUseCase,
)
from app.modules.oauth import (
    OAuthFlowPurpose,
    OAuthLoginAuthorizeUseCase,
    OAuthLoginCallbackUseCase,
    OAuthStateStore,
)
from app.modules.users import FirstTouchDto, UserDto

router = APIRouter(prefix="/auth", tags=["auth"])


def _first_touch(body: Optional[FirstTouchRequest]) -> Optional[FirstTouchDto]:
    if body is None:
        return None
    return FirstTouchDto(
        landing_url=body.landing_url,
        referer=body.referer,
        utm_source=body.utm_source,
        utm_medium=body.utm_medium,
        utm_campaign=body.utm_campaign,
        utm_content=body.utm_content,
        utm_term=body.utm_term,
        click_id=body.click_id,
        platform=body.platform,
    )


def _invite_codes(
    ref: Optional[str], ad: Optional[str], first_touch: Optional[FirstTouchRequest]
) -> InviteCodesDto:
    return InviteCodesDto(referral_code=ref, ad_link_code=ad, first_touch=_first_touch(first_touch))


@router.get(
    "/methods",
    response_model=CabinetMethodsResponse,
)
@inject
async def get_cabinet_methods(
    use_case: FromDishka[GetCabinetMethodsUseCase],
) -> CabinetMethodsResponse:
    methods = await use_case.execute()
    return CabinetMethodsResponse.model_validate(methods, from_attributes=True)


@router.post(
    "/telegram",
    response_model=CabinetAuthResponse,
    responses=error_responses(401, 403),
)
@inject
async def cabinet_telegram_login(
    body: TelegramWebAppLoginRequest,
    request: Request,
    response: Response,
    use_case: FromDishka[TelegramWebAppLoginUseCase],
    config: FromDishka[AppConfig],
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_telegram_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> CabinetAuthResponse:
    try:
        _, issued = await use_case.execute(
            body.init_data,
            resolve_client_ip(request),
            request.headers.get("user-agent"),
            body.legal_locale,
            _first_touch(body.first_touch),
        )
    except AppError as error:
        if error.code in TELEGRAM_FAILURES:
            await guard.record_failure()
        raise
    set_audience_cookies(response, issued, config.secure_cookies, SessionAudience.CABINET)
    return CabinetAuthResponse(access_token=issued.access_token, expires_in=TTL_15M)


@router.post(
    "/email/code",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit(key="cabinet_email_code", limit=30, window_seconds=TIME_1M))],
    responses=error_responses(401, 403),
)
@inject
async def cabinet_email_code(
    body: RequestEmailCodeRequest, request: Request, use_case: FromDishka[RequestEmailCodeUseCase]
) -> None:
    await use_case.execute(
        body.email,
        body.locale,
        _invite_codes(body.ref, body.ad, body.first_touch),
        captcha_token=body.captcha_token,
        client_ip=resolve_client_ip(request),
        device_token=request.cookies.get(EMAIL_DEVICE_COOKIE),
    )


@router.post(
    "/email/verify",
    response_model=CabinetAuthResponse,
    responses=error_responses(401, 403, 409),
)
@inject
async def cabinet_email_verify(
    body: VerifyEmailCodeRequest,
    request: Request,
    response: Response,
    use_case: FromDishka[VerifyEmailCodeUseCase],
    config: FromDishka[AppConfig],
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_email_verify_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> CabinetAuthResponse:
    try:
        _, issued = await use_case.execute(
            body.email,
            body.code,
            resolve_client_ip(request),
            request.headers.get("user-agent"),
            body.legal_locale,
            request.cookies.get(EMAIL_DEVICE_COOKIE),
        )
    except AppError as error:
        if error.code in EMAIL_VERIFY_FAILURES:
            await guard.record_failure()
        raise
    set_audience_cookies(response, issued, config.secure_cookies, SessionAudience.CABINET)
    set_email_device_cookie(
        response, body.email, config.jwt_secret.get_secret_value(), config.secure_cookies
    )
    return CabinetAuthResponse(access_token=issued.access_token, expires_in=TTL_15M)


@router.post(
    "/review",
    response_model=CabinetAuthResponse,
    dependencies=[Depends(rate_limit(key="cabinet_review", limit=10, window_seconds=TIME_1M))],
    responses=error_responses(401, 403),
)
@inject
async def cabinet_review_login(
    body: ReviewSignInRequest,
    request: Request,
    response: Response,
    use_case: FromDishka[ReviewSignInUseCase],
    config: FromDishka[AppConfig],
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_review_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> CabinetAuthResponse:
    try:
        _, issued = await use_case.execute(
            body.login,
            body.password,
            resolve_client_ip(request),
            request.headers.get("user-agent"),
            body.legal_locale,
        )
    except AuthenticationError:
        await guard.record_failure()
        raise
    set_audience_cookies(response, issued, config.secure_cookies, SessionAudience.CABINET)
    return CabinetAuthResponse(access_token=issued.access_token, expires_in=TTL_15M)


@router.post(
    "/telegram/deeplink",
    response_model=DeeplinkResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_telegram_deeplink", limit=20, window_seconds=TIME_1M))
    ],
    responses=error_responses(401),
)
@inject
async def cabinet_telegram_deeplink(
    body: TelegramDeeplinkRequest,
    request: Request,
    response: Response,
    use_case: FromDishka[RequestDeeplinkUseCase],
    config: FromDishka[AppConfig],
) -> DeeplinkResponse:
    ticket = await use_case.execute(
        _invite_codes(body.ref, body.ad, body.first_touch),
        confirm_in_bot=body.confirm_in_bot,
        client_ip=resolve_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    if ticket.binding is not None:
        set_oauth_binding_cookie(
            response,
            ticket.binding,
            config.secure_cookies,
            SessionAudience.CABINET,
            name=DEEPLINK_BINDING_COOKIE,
        )
    return DeeplinkResponse.model_validate(ticket, from_attributes=True)


@router.post(
    "/telegram/actions/check",
    response_model=BotSignInCheckResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_telegram_check", limit=60, window_seconds=TIME_1M))
    ],
    responses=error_responses(401, 403),
)
@inject
async def cabinet_telegram_check(
    body: BotSignInCheckRequest,
    request: Request,
    response: Response,
    use_case: FromDishka[CheckBotSignInUseCase],
    config: FromDishka[AppConfig],
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_telegram_check_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> BotSignInCheckResponse:
    try:
        issued = await use_case.execute(
            body.token,
            request.cookies.get(DEEPLINK_BINDING_COOKIE),
            resolve_client_ip(request),
            request.headers.get("user-agent"),
            body.legal_locale,
        )
    except AppError as error:
        if error.code in BOT_SIGNIN_FAILURES:
            await guard.record_failure()
        raise
    if issued is None:
        return BotSignInCheckResponse()
    clear_oauth_binding_cookie(response, name=DEEPLINK_BINDING_COOKIE)
    set_audience_cookies(response, issued, config.secure_cookies, SessionAudience.CABINET)
    return BotSignInCheckResponse(
        session=CabinetAuthResponse(access_token=issued.access_token, expires_in=TTL_15M)
    )


@router.post(
    "/telegram/signin",
    response_model=CabinetAuthResponse,
    dependencies=[
        Depends(rate_limit(key="cabinet_telegram_signin", limit=20, window_seconds=TIME_1M))
    ],
    responses=error_responses(401, 403),
)
@inject
async def cabinet_telegram_signin(
    body: BotSignInRequest,
    request: Request,
    response: Response,
    use_case: FromDishka[BotSignInUseCase],
    config: FromDishka[AppConfig],
    guard: FailureLimit = Depends(
        failure_rate_limit(key="cabinet_telegram_signin_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> CabinetAuthResponse:
    try:
        _, issued = await use_case.execute(
            body.token,
            request.cookies.get(DEEPLINK_BINDING_COOKIE),
            resolve_client_ip(request),
            request.headers.get("user-agent"),
            body.legal_locale,
        )
    except AppError as error:
        if error.code in BOT_SIGNIN_FAILURES:
            await guard.record_failure()
        raise
    clear_oauth_binding_cookie(response, name=DEEPLINK_BINDING_COOKIE)
    set_audience_cookies(response, issued, config.secure_cookies, SessionAudience.CABINET)
    return CabinetAuthResponse(access_token=issued.access_token, expires_in=TTL_15M)


@router.post(
    "/oauth/{provider}/authorize",
    response_model=OAuthAuthorizeResponse,
    dependencies=[Depends(rate_limit(key="oauth_authorize", limit=30, window_seconds=TIME_1M))],
    responses=error_responses(400, 401, 403),
)
@inject
async def oauth_authorize(
    provider: OAuthProvider,
    body: OAuthAuthorizeRequest,
    request: Request,
    response: Response,
    dashboard: FromDishka[OAuthLoginAuthorizeUseCase],
    cabinet: FromDishka[CabinetOAuthAuthorizeUseCase],
    config: FromDishka[AppConfig],
) -> OAuthAuthorizeResponse:
    if body.audience == "dashboard":
        forbid_cabinet_proxy(request)
        try:
            url, binding = await dashboard.execute(provider)
        except AuthenticationError as error:
            raise ValidationError(str(error), code=error.code) from error
        audience = SessionAudience.DASHBOARD
    else:
        url, binding = await cabinet.execute(
            provider, _invite_codes(body.ref, body.ad, body.first_touch)
        )
        audience = SessionAudience.CABINET
    set_oauth_binding_cookie(response, binding, config.secure_cookies, audience)
    return OAuthAuthorizeResponse(url=url)


@router.post(
    "/oauth/{provider}/callback",
    response_model=OAuthSignInResponse,
    dependencies=[Depends(rate_limit(key="oauth_callback", limit=30, window_seconds=TIME_1M))],
    responses=error_responses(401, 403),
)
@inject
async def oauth_callback(
    provider: OAuthProvider,
    body: OAuthCallbackRequest,
    request: Request,
    response: Response,
    state_store: FromDishka[OAuthStateStore],
    dashboard: FromDishka[OAuthLoginCallbackUseCase],
    cabinet: FromDishka[CabinetOAuthCallbackUseCase],
    config: FromDishka[AppConfig],
    guard: FailureLimit = Depends(
        failure_rate_limit(key="oauth_callback_fail", limit=20, window_seconds=TIME_1M)
    ),
) -> Union[OAuthSignInResponse, JSONResponse]:
    binding = request.cookies.get(OAUTH_BINDING_COOKIE)
    client_ip = resolve_client_ip(request)
    user_agent = request.headers.get("user-agent")
    # the state says whose sign-in this is; the flow below spends it
    is_dashboard = await state_store.peek_purpose(body.state) is OAuthFlowPurpose.LOGIN
    if is_dashboard:
        forbid_cabinet_proxy(request)
    try:
        if is_dashboard:
            user, issued = await dashboard.execute(
                provider, body.code, body.state, binding, client_ip, user_agent
            )
        else:
            user, issued = await cabinet.execute(
                provider, body.code, body.state, binding, client_ip, user_agent, body.legal_locale
            )
    except AppError as error:
        if error.code in OAUTH_CALLBACK_FAILURES:
            await guard.record_failure()
        # the state is single-use, so the binding is dead on any failure
        error_response = JSONResponse(
            status_code=status_for(error), content={"detail": str(error), "code": error.code.value}
        )
        clear_oauth_binding_cookie(error_response)
        return error_response
    audience = SessionAudience.DASHBOARD if is_dashboard else SessionAudience.CABINET
    set_audience_cookies(response, issued, config.secure_cookies, audience)
    clear_oauth_binding_cookie(response)
    return OAuthSignInResponse(
        access_token=issued.access_token,
        expires_in=TTL_15M,
        id=user.id,
        login=user.login,
        role=user.role,
    )


@router.post(
    "/sessions/actions/revoke-others",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        Depends(rate_limit(key="cabinet_revoke_others", limit=5, window_seconds=TIME_1M))
    ],
    responses=error_responses(401, 403),
)
@inject
async def revoke_other_sessions(
    request: Request,
    use_case: FromDishka[RevokeOtherCabinetSessionsUseCase],
    dashboard_use_case: FromDishka[RevokeOtherSessionsUseCase],
    user: UserDto = Depends(get_current_user),
    session_id: int = Depends(get_current_session_id),
    auth: AuthContext = Depends(get_auth_context),
) -> None:
    # one path for both audiences: each ends the other sessions of its own kind
    if auth.audience is SessionAudience.DASHBOARD:
        await dashboard_use_case(
            user,
            RevokeOtherSessionsDto(
                current_session_id=session_id, client_ip=resolve_client_ip(request)
            ),
        )
        return
    await use_case(user, session_id)

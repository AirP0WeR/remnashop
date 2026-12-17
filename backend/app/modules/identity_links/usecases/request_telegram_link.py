from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.cabinet_auth import DeeplinkTicketDto, InviteCodesDto, RequestDeeplinkUseCase
from app.modules.identity_links.dto import RequestTelegramLinkDto
from app.modules.users import UserDto


class RequestTelegramLinkUseCase(UseCase[RequestTelegramLinkDto, DeeplinkTicketDto, UserDto]):
    """The same bot link as sign-in, but its start token remembers who asked to link."""

    required_permission = Permission.PUBLIC

    def __init__(self, request_deeplink_use_case: RequestDeeplinkUseCase) -> None:
        self._request_deeplink_use_case = request_deeplink_use_case

    async def _execute(self, user: UserDto, data: RequestTelegramLinkDto) -> DeeplinkTicketDto:
        return await self._request_deeplink_use_case.execute(
            InviteCodesDto(),
            link_user_id=user.id,
            confirm_in_bot=data.confirm_in_bot,
            from_dashboard=data.from_dashboard,
        )

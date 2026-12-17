from typing import Optional

from app.core.constants import T_ME, TTL_5M, WEBAUTH_START_PREFIX
from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import AuthenticationError
from app.core.utils.http import describe_device
from app.modules.cabinet_auth.deeplink_store import DeeplinkStore
from app.modules.cabinet_auth.dto import DeeplinkTicketDto, InviteCodesDto
from app.modules.oauth import new_binding
from app.modules.settings import SettingsRepository, bot_username


class RequestDeeplinkUseCase:
    def __init__(
        self, settings_repository: SettingsRepository, store: DeeplinkStore, uow: UnitOfWork
    ) -> None:
        self._settings_repository = settings_repository
        self._store = store
        self._uow = uow

    async def execute(
        self,
        codes: InviteCodesDto,
        link_user_id: Optional[int] = None,
        confirm_in_bot: bool = False,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        from_dashboard: bool = False,
    ) -> DeeplinkTicketDto:
        async with self._uow:
            cabinet = await self._settings_repository.get_cabinet_auth_settings()
            bot = await self._settings_repository.get_bot_settings()
        # linking an account to Telegram stays with the Mini App's switch; staff link
        # theirs from the dashboard for the bot and notifications, sign-in or not
        enabled = from_dashboard or (
            cabinet.telegram_enabled
            if link_user_id is not None
            else cabinet.telegram_deeplink_enabled
        )
        if not enabled or bot.token is None:
            raise AuthenticationError(
                "Telegram sign-in is disabled", code=ErrorCode.CABINET_TELEGRAM_DISABLED
            )
        username = await bot_username(bot)
        if username is None:
            raise AuthenticationError(
                "The bot is unreachable", code=ErrorCode.OAUTH_PROVIDER_UNREACHABLE
            )
        # a sign-in link only works in the browser that asked for it, so a link
        # sent to someone else can't sign them into the sender's account; a link
        # to an account is already tied to that account's session
        binding, binding_hash = (None, None) if link_user_id is not None else new_binding()
        # a sign-in confirmed in the bot shows where it was asked from
        shows_requester = confirm_in_bot and link_user_id is None
        token = await self._store.create(
            codes,
            link_user_id,
            binding_hash,
            confirm_in_bot,
            requester_ip=client_ip if shows_requester else None,
            requester_device=describe_device(user_agent) if shows_requester else None,
        )
        return DeeplinkTicketDto(
            bot_url=f"{T_ME}{username}?start={WEBAUTH_START_PREFIX}{token}",
            token=token,
            expires_in=TTL_5M,
            binding=binding,
        )

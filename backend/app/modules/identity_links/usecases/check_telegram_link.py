from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import AuthenticationError, ConflictError
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.cabinet_auth import DeeplinkStore
from app.modules.identity_links.dto import (
    CheckTelegramLinkDto,
    IdentityClaimDto,
    IdentityKind,
    TelegramLinkCheckDto,
)
from app.modules.identity_links.linker import IdentityLinker
from app.modules.settings import SettingsRepository
from app.modules.users import UserDto


def _expired() -> AuthenticationError:
    return AuthenticationError("The link request has expired", code=ErrorCode.DEEPLINK_EXPIRED)


class CheckTelegramLinkUseCase(UseCase[CheckTelegramLinkDto, TelegramLinkCheckDto, UserDto]):
    """The tab that asked polls here; once the bot is answered, the link is made."""

    required_permission = Permission.PUBLIC

    def __init__(
        self,
        settings_repository: SettingsRepository,
        store: DeeplinkStore,
        linker: IdentityLinker,
        uow: UnitOfWork,
    ) -> None:
        self._settings_repository = settings_repository
        self._store = store
        self._linker = linker
        self._uow = uow

    async def _execute(self, user: UserDto, data: CheckTelegramLinkDto) -> TelegramLinkCheckDto:
        async with self._uow:
            cabinet = await self._settings_repository.get_cabinet_auth_settings()
        if not cabinet.telegram_enabled and not data.from_dashboard:
            raise AuthenticationError(
                "Telegram sign-in is disabled", code=ErrorCode.CABINET_TELEGRAM_DISABLED
            )
        # the answer first: the bot writes it before dropping the start ticket
        answer = await self._store.peek_answer(data.token)
        if answer is None:
            ticket = await self._store.peek(data.token)
            if ticket is None or ticket.link_user_id != user.id or not ticket.confirm_in_bot:
                raise _expired()
            return TelegramLinkCheckDto()
        # another account's request is left for that account
        if answer.link_user_id != user.id:
            raise _expired()
        # taken once: two polls don't both link
        if await self._store.take_answer(data.token) is None:
            raise _expired()
        if answer.taken:
            raise ConflictError(
                "Staff account can't be merged", code=ErrorCode.MERGE_ACCOUNT_PRIVILEGED
            )
        if answer.profile is None:
            raise AuthenticationError(
                "The link was declined in Telegram", code=ErrorCode.DEEPLINK_DECLINED
            )
        result = await self._linker.link(
            user,
            IdentityClaimDto(kind=IdentityKind.TELEGRAM, telegram=answer.profile),
            data.client_ip,
        )
        return TelegramLinkCheckDto(result=result)

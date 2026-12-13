from typing import Optional

from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, RegistrationSource
from app.core.error_codes import ErrorCode
from app.core.exceptions import AuthenticationError
from app.modules.auth import IssuedSession
from app.modules.cabinet_auth.deeplink_store import DeeplinkStore
from app.modules.cabinet_auth.sign_in import CabinetSignIn
from app.modules.oauth import binding_matches
from app.modules.settings import SettingsRepository


def _expired() -> AuthenticationError:
    return AuthenticationError("The sign-in link has expired", code=ErrorCode.DEEPLINK_EXPIRED)


def _other_browser() -> AuthenticationError:
    return AuthenticationError(
        "The sign-in was asked from another browser", code=ErrorCode.DEEPLINK_OTHER_BROWSER
    )


class CheckBotSignInUseCase:
    """The cabinet tab that asked polls here; once the bot confirms, it gets the session."""

    def __init__(
        self,
        settings_repository: SettingsRepository,
        store: DeeplinkStore,
        sign_in: CabinetSignIn,
        uow: UnitOfWork,
    ) -> None:
        self._settings_repository = settings_repository
        self._store = store
        self._sign_in = sign_in
        self._uow = uow

    async def execute(
        self,
        token: str,
        binding: Optional[str],
        client_ip: str,
        user_agent: Optional[str],
        legal_locale: Optional[Locale] = None,
    ) -> Optional[IssuedSession]:
        async with self._uow:
            cabinet = await self._settings_repository.get_cabinet_auth_settings()
        if not cabinet.telegram_deeplink_enabled:
            raise AuthenticationError(
                "Telegram sign-in is disabled", code=ErrorCode.CABINET_TELEGRAM_DISABLED
            )
        # the answer first: the bot writes it before dropping the start ticket
        answer = await self._store.peek_answer(token)
        if answer is None:
            ticket = await self._store.peek(token)
            if ticket is None or ticket.link_user_id is not None or not ticket.confirm_in_bot:
                raise _expired()
            if not binding_matches(binding, ticket.binding_hash):
                raise _other_browser()
            return None
        # a link answer must never sign anybody in
        if answer.link_user_id is not None:
            raise _expired()
        # only the browser that asked: a start link handed to someone else signs the
        # sender into nothing; left unspent for the right one
        if not binding_matches(binding, answer.binding_hash):
            raise _other_browser()
        # taken once: two polls don't both sign in
        if await self._store.take_answer(token) is None:
            raise _expired()
        if answer.profile is None:
            raise AuthenticationError(
                "The sign-in was declined in Telegram", code=ErrorCode.DEEPLINK_SIGNIN_DECLINED
            )
        _, issued = await self._sign_in.telegram(
            answer.profile,
            answer.codes,
            client_ip,
            user_agent,
            source=RegistrationSource.CABINET_BOT_LINK,
            legal_locale=legal_locale,
        )
        return issued

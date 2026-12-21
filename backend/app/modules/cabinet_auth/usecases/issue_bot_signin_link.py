from typing import Final, Optional

from app.core.config import AppConfig
from app.modules.cabinet_auth.deeplink_store import DeeplinkStore
from app.modules.cabinet_auth.dto import BotSignInGrantDto, BotSignInLinkDto, TelegramProfileDto

# a fragment, not a query: it never reaches a proxy log or a Referer
_SIGNIN_PATH: Final[str] = "/login/bot#token="


class IssueBotSignInLinkUseCase:
    """The bot's side: spends the cabinet's start link, hands back a one-time sign-in URL."""

    def __init__(self, store: DeeplinkStore, config: AppConfig) -> None:
        self._store = store
        self._config = config

    async def execute(
        self, start_token: str, profile: TelegramProfileDto
    ) -> Optional[BotSignInLinkDto]:
        cabinet_url = self._config.cabinet.url
        if not cabinet_url:
            return None
        ticket = await self._store.take_start(start_token)
        # a link is always confirmed in the bot, never through a URL
        if ticket is None or ticket.confirm_in_bot or ticket.link_user_id is not None:
            return None
        token = await self._store.issue_signin(
            BotSignInGrantDto(
                profile=profile,
                codes=ticket.codes,
                binding_hash=ticket.binding_hash,
            )
        )
        return BotSignInLinkDto(url=f"{cabinet_url}{_SIGNIN_PATH}{token}")

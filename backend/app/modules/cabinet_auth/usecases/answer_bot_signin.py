from typing import Optional

from app.modules.cabinet_auth.deeplink_store import DeeplinkStore
from app.modules.cabinet_auth.dto import TelegramProfileDto


class AnswerBotSignInUseCase:
    """The bot's side: the Telegram account confirms (with its profile) or declines a sign-in."""

    def __init__(self, store: DeeplinkStore) -> None:
        self._store = store

    async def execute(self, start_token: str, profile: Optional[TelegramProfileDto]) -> bool:
        return await self._store.answer(start_token, profile, link=False)

from typing import Optional

from app.modules.cabinet_auth import DeeplinkStore, TelegramProfileDto


class AnswerTelegramLinkUseCase:
    """The bot's side: the Telegram account confirms (with its profile) or declines a link."""

    def __init__(self, store: DeeplinkStore) -> None:
        self._store = store

    async def execute(
        self, start_token: str, profile: Optional[TelegramProfileDto], *, taken: bool = False
    ) -> bool:
        return await self._store.answer(start_token, profile, link=True, taken=taken)

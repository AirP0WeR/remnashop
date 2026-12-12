from typing import Optional

from app.modules.cabinet_auth.deeplink_store import DeeplinkStore
from app.modules.cabinet_auth.dto import BotSignInRequestDto


class DescribeBotSignInUseCase:
    """The bot's side: where a sign-in to confirm here was asked from."""

    def __init__(self, store: DeeplinkStore) -> None:
        self._store = store

    async def execute(self, start_token: str) -> Optional[BotSignInRequestDto]:
        ticket = await self._store.peek(start_token)
        if ticket is None or ticket.link_user_id is not None or not ticket.confirm_in_bot:
            return None
        return BotSignInRequestDto(ip=ticket.requester_ip or "", device=ticket.requester_device)

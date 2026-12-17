from typing import Optional

from app.core.db.uow import UnitOfWork
from app.modules.cabinet_auth import DeeplinkStore
from app.modules.identity_links.dto import TelegramLinkRequestDto
from app.modules.users import UserRepository


def _masked_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


class DescribeTelegramLinkUseCase:
    """The bot's side: which account a link start asks this Telegram to join."""

    def __init__(
        self, store: DeeplinkStore, user_repository: UserRepository, uow: UnitOfWork
    ) -> None:
        self._store = store
        self._user_repository = user_repository
        self._uow = uow

    async def execute(self, start_token: str) -> Optional[TelegramLinkRequestDto]:
        ticket = await self._store.peek(start_token)
        if ticket is None or ticket.link_user_id is None or not ticket.confirm_in_bot:
            return None
        async with self._uow:
            user = await self._user_repository.find_by_id(ticket.link_user_id)
        if user is None:
            return None
        # the start link may have been handed to someone else: only a hint of whose account
        account = _masked_email(user.email) if user.email else user.name
        return TelegramLinkRequestDto(user_id=user.id, account=account, is_staff=user.is_privileged)

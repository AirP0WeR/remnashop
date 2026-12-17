import hashlib
import secrets
from typing import Final, Optional, Union

from pydantic import TypeAdapter
from redis.asyncio import Redis

from app.core.constants import REDIS_KEY_PREFIX, TTL_5M
from app.modules.cabinet_auth.dto import (
    BotAnswerDto,
    BotSignInGrantDto,
    InviteCodesDto,
    StartTicketDto,
    TelegramProfileDto,
)

_TOKEN_PREFIX: Final[str] = f"{REDIS_KEY_PREFIX}cabinet:webauth:token:"
_SIGNIN_PREFIX: Final[str] = f"{REDIS_KEY_PREFIX}cabinet:webauth:signin:"
_ANSWER_PREFIX: Final[str] = f"{REDIS_KEY_PREFIX}cabinet:webauth:answer:"
_TICKET_ADAPTER: Final[TypeAdapter[StartTicketDto]] = TypeAdapter(StartTicketDto)
_GRANT_ADAPTER: Final[TypeAdapter[BotSignInGrantDto]] = TypeAdapter(BotSignInGrantDto)
_ANSWER_ADAPTER: Final[TypeAdapter[BotAnswerDto]] = TypeAdapter(BotAnswerDto)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _start_ticket(raw: Optional[Union[bytes, str]]) -> Optional[StartTicketDto]:
    return None if raw is None else _TICKET_ADAPTER.validate_json(raw)


class DeeplinkStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def create(
        self,
        codes: InviteCodesDto,
        link_user_id: Optional[int] = None,
        binding_hash: Optional[str] = None,
        confirm_in_bot: bool = False,
        requester_ip: Optional[str] = None,
        requester_device: Optional[str] = None,
    ) -> str:
        token = secrets.token_urlsafe(32)
        ticket = StartTicketDto(
            codes=codes,
            link_user_id=link_user_id,
            binding_hash=binding_hash,
            confirm_in_bot=confirm_in_bot,
            requester_ip=requester_ip,
            requester_device=requester_device,
        )
        await self._redis.set(
            f"{_TOKEN_PREFIX}{_hash(token)}", _TICKET_ADAPTER.dump_json(ticket), ex=TTL_5M
        )
        return token

    async def peek(self, token: str) -> Optional[StartTicketDto]:
        return _start_ticket(await self._redis.get(f"{_TOKEN_PREFIX}{_hash(token)}"))

    async def take_start(self, token: str) -> Optional[StartTicketDto]:
        # getdel: one start link mints at most one sign-in token
        return _start_ticket(await self._redis.getdel(f"{_TOKEN_PREFIX}{_hash(token)}"))

    async def issue_signin(self, grant: BotSignInGrantDto) -> str:
        token = secrets.token_urlsafe(32)
        await self._redis.set(
            f"{_SIGNIN_PREFIX}{_hash(token)}", _GRANT_ADAPTER.dump_json(grant), ex=TTL_5M
        )
        return token

    async def peek_signin(self, token: str) -> Optional[BotSignInGrantDto]:
        raw = await self._redis.get(f"{_SIGNIN_PREFIX}{_hash(token)}")
        return None if raw is None else _GRANT_ADAPTER.validate_json(raw)

    async def take_signin(self, token: str) -> Optional[BotSignInGrantDto]:
        raw = await self._redis.getdel(f"{_SIGNIN_PREFIX}{_hash(token)}")
        return None if raw is None else _GRANT_ADAPTER.validate_json(raw)

    async def answer(
        self,
        token: str,
        profile: Optional[TelegramProfileDto],
        *,
        link: bool,
        taken: bool = False,
    ) -> bool:
        """The bot's confirm (with the profile) or decline (None) of a link or sign-in
        start ticket the cabinet tab waits on."""
        ticket = await self.peek(token)
        if ticket is None or not ticket.confirm_in_bot or (ticket.link_user_id is not None) != link:
            return False
        answer = BotAnswerDto(
            link_user_id=ticket.link_user_id,
            profile=profile,
            codes=ticket.codes,
            binding_hash=ticket.binding_hash,
            taken=taken,
        )
        # written before the ticket goes, so a poll in between finds one of the two;
        # nx: a confirm and a decline racing can't both count
        stored = await self._redis.set(
            f"{_ANSWER_PREFIX}{_hash(token)}", _ANSWER_ADAPTER.dump_json(answer), ex=TTL_5M, nx=True
        )
        await self._redis.delete(f"{_TOKEN_PREFIX}{_hash(token)}")
        return bool(stored)

    async def peek_answer(self, token: str) -> Optional[BotAnswerDto]:
        raw = await self._redis.get(f"{_ANSWER_PREFIX}{_hash(token)}")
        return None if raw is None else _ANSWER_ADAPTER.validate_json(raw)

    async def take_answer(self, token: str) -> Optional[BotAnswerDto]:
        raw = await self._redis.getdel(f"{_ANSWER_PREFIX}{_hash(token)}")
        return None if raw is None else _ANSWER_ADAPTER.validate_json(raw)

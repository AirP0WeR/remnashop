import secrets
import string
from datetime import datetime
from typing import Final, Optional

from app.core.enums import ReferralLinkMode
from app.modules.referrals.invite_repository import ReferralInviteRepository
from app.modules.referrals.repository import ReferralRepository
from app.modules.users import UserRepository

_TOKEN_ALPHABET: Final[str] = string.ascii_uppercase + string.digits
# longer than a generated referral code (8), so the two read differently in a link
INVITE_TOKEN_LENGTH: Final[int] = 12


def generate_invite_token() -> str:
    return "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(INVITE_TOKEN_LENGTH))


class ReferralInvitations:
    """What a `ref_` code from a link means: a one-time link or a permanent code,
    the latter counting only in the PERMANENT mode. Callers hold the transaction."""

    def __init__(
        self,
        invite_repository: ReferralInviteRepository,
        referral_repository: ReferralRepository,
        user_repository: UserRepository,
    ) -> None:
        self._invite_repository = invite_repository
        self._referral_repository = referral_repository
        self._user_repository = user_repository

    async def admits(self, code: str, now: datetime) -> bool:
        if await self._invite_repository.find_live_owner(code, now) is not None:
            return True
        return await self._permanent_code_owner(code) is not None

    async def redeem(self, code: str, user_id: int, now: datetime) -> Optional[str]:
        """Inside the new user's transaction: spends a one-time link, so a rollback
        gives it back. The permanent code of whoever invited them, or None."""
        owner_id = await self._invite_repository.claim(code, user_id, now)
        if owner_id is not None:
            owner = await self._user_repository.find_by_id(owner_id)
            return owner.referral_code if owner is not None else None
        # the PERMANENT mode passes the code on as before; attaching skips a dead one
        settings = await self._referral_repository.get_settings()
        return code if settings.link_mode is ReferralLinkMode.PERMANENT else None

    async def _permanent_code_owner(self, code: str) -> Optional[int]:
        settings = await self._referral_repository.get_settings()
        if settings.link_mode is not ReferralLinkMode.PERMANENT:
            return None
        owner = await self._user_repository.find_by_referral_code(code)
        if owner is None or owner.is_blocked or owner.deleted_at is not None:
            return None
        return owner.id

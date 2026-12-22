from collections.abc import Iterable
from datetime import datetime
from typing import Optional, Protocol

from app.core.enums import OAuthProvider, SessionAudience
from app.modules.users.dto import UserDto


class SessionRevoker(Protocol):
    async def revoke_all_by_user(
        self,
        user_id: int,
        *,
        keep_session_id: Optional[int] = None,
        audience: Optional[SessionAudience] = None,
    ) -> None: ...


class SubscriptionRevoker(Protocol):
    async def revoke_all_by_user(self, user_id: int) -> None: ...

    async def revoke_all_by_users(self, user_ids: list[int]) -> None: ...


class PasskeyRevoker(Protocol):
    async def delete_all_by_user(self, user_id: int) -> int: ...


class SavedMethodEraser(Protocol):
    async def delete_all_by_user(self, user_id: int) -> int: ...


class OAuthIdentityLookup(Protocol):
    async def user_ids_with_identities(
        self, user_ids: list[int], providers: Iterable[OAuthProvider]
    ) -> set[int]: ...


class SignInMethodCheck(Protocol):
    async def assert_one_left(
        self,
        user: UserDto,
        *,
        without_provider: Optional[OAuthProvider] = None,
        without_passkey: bool = False,
    ) -> None: ...


class PromocodeLiveness(Protocol):
    async def is_live(self, promocode_id: int) -> bool: ...


class ReferralCodeRedeemer(Protocol):
    # inside the new user's transaction; the inviter's permanent code, or None
    async def redeem(self, code: str, user_id: int, now: datetime) -> Optional[str]: ...

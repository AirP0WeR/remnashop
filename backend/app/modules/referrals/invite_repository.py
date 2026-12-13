from datetime import datetime
from typing import Optional, cast

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.models.referral_invite import ReferralInvite
from app.core.db.models.user import User
from app.modules.referrals.dto import ReferralInviteDto


class ReferralInviteRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _to_dto(self, row: ReferralInvite) -> ReferralInviteDto:
        return ReferralInviteDto.model_validate(row, from_attributes=True)

    async def create(self, owner_id: int, token: str, expires_at: datetime) -> ReferralInviteDto:
        row = ReferralInvite(owner_id=owner_id, token=token, expires_at=expires_at)
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)
        return self._to_dto(row)

    async def list_live(self, owner_id: int, now: datetime) -> list[ReferralInviteDto]:
        rows = await self.session.scalars(
            select(ReferralInvite)
            .where(
                ReferralInvite.owner_id == owner_id,
                ReferralInvite.used_at.is_(None),
                ReferralInvite.expires_at > now,
            )
            .order_by(ReferralInvite.created_at, ReferralInvite.id)
        )
        return [self._to_dto(row) for row in rows]

    async def count_live(self, owner_id: int, now: datetime) -> int:
        count: Optional[int] = await self.session.scalar(
            select(func.count())
            .select_from(ReferralInvite)
            .where(
                ReferralInvite.owner_id == owner_id,
                ReferralInvite.used_at.is_(None),
                ReferralInvite.expires_at > now,
            )
        )
        return count or 0

    async def find_live_owner(self, token: str, now: datetime) -> Optional[int]:
        owner_id: Optional[int] = await self.session.scalar(
            select(ReferralInvite.owner_id)
            .join(User, User.id == ReferralInvite.owner_id)
            .where(
                ReferralInvite.token == token,
                ReferralInvite.used_at.is_(None),
                ReferralInvite.expires_at > now,
                User.is_blocked.is_(False),
                User.deleted_at.is_(None),
            )
        )
        return owner_id

    async def claim(self, token: str, user_id: int, now: datetime) -> Optional[int]:
        """Spends a live link of an active owner; the owner's id, or None when
        it's spent, expired, unknown or its owner can't invite."""
        usable_owner = select(User.id).where(
            User.id == ReferralInvite.owner_id,
            User.id != user_id,
            User.is_blocked.is_(False),
            User.deleted_at.is_(None),
        )
        owner_id: Optional[int] = await self.session.scalar(
            update(ReferralInvite)
            .where(
                ReferralInvite.token == token,
                ReferralInvite.used_at.is_(None),
                ReferralInvite.expires_at > now,
                usable_owner.exists(),
            )
            .values(used_at=now, used_by_id=user_id)
            .returning(ReferralInvite.owner_id)
        )
        return owner_id

    async def delete_unused_expired(self, before: datetime) -> int:
        result = await self.session.execute(
            delete(ReferralInvite).where(
                ReferralInvite.used_at.is_(None), ReferralInvite.expires_at < before
            )
        )
        return cast(CursorResult, result).rowcount

from typing import Optional

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.models.support_ticket import SupportMessage, SupportTicket
from app.core.db.models.user import User
from app.core.enums import Role
from app.core.error_codes import ErrorCode
from app.core.exceptions import NotFoundError
from app.core.utils.time import datetime_now
from app.modules.support.dto import (
    MessageDto,
    OpenTicketDto,
    ReadTicketDto,
    TicketDto,
    TicketPageDto,
)


class SupportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _to_dto(self, row: SupportTicket) -> TicketDto:
        return TicketDto.model_validate(row, from_attributes=True)

    def _scope(self, owner: Optional[int]) -> ColumnElement[bool]:
        if owner is not None:
            return SupportTicket.user_id == owner
        # A former customer's account may now belong to staff.
        return SupportTicket.user_id.in_(
            select(User.id).where(User.role == Role.USER, User.deleted_at.is_(None))
        )

    async def list_tickets(
        self, owner: Optional[int], data: TicketPageDto
    ) -> tuple[list[TicketDto], int]:
        scope = self._scope(owner)
        stmt = select(SupportTicket).where(scope)
        if owner is None:
            stmt = stmt.order_by(SupportTicket.closed, SupportTicket.answered)
        stmt = stmt.order_by(SupportTicket.updated_at.desc(), SupportTicket.id.desc())
        rows = await self.session.scalars(
            stmt.offset((data.page - 1) * data.page_size).limit(data.page_size)
        )
        total = await self.session.scalar(
            select(func.count()).select_from(SupportTicket).where(scope)
        )
        return [self._to_dto(row) for row in rows], total or 0

    async def get_by_id(
        self, ticket_id: int, owner: Optional[int], *, lock: bool = False
    ) -> TicketDto:
        stmt = select(SupportTicket).where(SupportTicket.id == ticket_id, self._scope(owner))
        # Keep ownership stable while reading messages, including during account merges.
        stmt = stmt.with_for_update(read=not lock).execution_options(populate_existing=True)
        row = await self.session.scalar(stmt)
        if row is None:
            raise NotFoundError("Ticket not found", code=ErrorCode.NOT_FOUND)
        return self._to_dto(row)

    async def messages(self, data: ReadTicketDto) -> tuple[list[MessageDto], int]:
        scope = SupportMessage.ticket_id == data.ticket_id
        stmt = select(SupportMessage).where(scope).order_by(SupportMessage.id.desc())
        rows = await self.session.scalars(
            stmt.offset((data.page - 1) * data.page_size).limit(data.page_size)
        )
        total = await self.session.scalar(
            select(func.count()).select_from(SupportMessage).where(scope)
        )
        items = [MessageDto.model_validate(row, from_attributes=True) for row in rows]
        return items[::-1], total or 0

    async def create(self, user_id: int, data: OpenTicketDto) -> TicketDto:
        row = SupportTicket(user_id=user_id, subject=data.subject)
        self.session.add(row)
        await self.session.flush()
        self.session.add(SupportMessage(ticket_id=row.id, body=data.body, staff=False))
        return self._to_dto(row)

    async def reply(self, ticket_id: int, body: str, *, staff: bool) -> None:
        self.session.add(SupportMessage(ticket_id=ticket_id, body=body, staff=staff))
        await self.session.execute(
            update(SupportTicket)
            .where(SupportTicket.id == ticket_id)
            .values(answered=staff, updated_at=datetime_now())
        )

    async def close(self, ticket_id: int) -> None:
        await self.session.execute(
            update(SupportTicket)
            .where(SupportTicket.id == ticket_id)
            .values(closed=True, updated_at=datetime_now())
        )

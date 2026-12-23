import asyncio

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.db.models import SupportMessage, SupportTicket, User
from app.core.db.uow import UnitOfWork
from app.core.enums import Role
from app.core.exceptions import ConflictError
from app.modules.settings import SettingsRepository
from app.modules.support.dto import OpenTicketDto, ReplyDto
from app.modules.support.repository import SupportRepository
from app.modules.support.usecases import CloseTicketUseCase, ReplyToTicketUseCase
from app.modules.users import UserRepository
from app.modules.users.dto import CreateUserDto
from tests.fakes.events import RecordingEventPublisher


async def test_close_and_reply_serialize(engine: AsyncEngine) -> None:
    # Separate connections need committed data, outside the per-test savepoint.
    async with AsyncSession(engine) as seed:
        users = UserRepository(seed)
        customer = await users.create(CreateUserDto(name="Customer"))
        owner = await users.create(CreateUserDto(name="Operator", role=Role.OWNER))
        ticket = await SupportRepository(seed).create(
            customer.id, OpenTicketDto(subject="Connection", body="Question")
        )
        await seed.commit()
    try:
        log = RecordingEventPublisher()
        async with AsyncSession(engine) as first, AsyncSession(engine) as second:
            close = CloseTicketUseCase(SupportRepository(first), log, UnitOfWork(first))
            reply = ReplyToTicketUseCase(
                SupportRepository(second), SettingsRepository(second), UnitOfWork(second), log
            )
            closed, sent = await asyncio.gather(
                close(owner, ticket.id),
                reply(owner, ReplyDto(ticket_id=ticket.id, body="Reply")),
                return_exceptions=True,
            )
        assert closed is None
        assert sent is None or isinstance(sent, ConflictError)
        assert [event.action for event in log.events] == (["close"] if sent else ["reply", "close"])
        async with AsyncSession(engine) as check:
            assert await check.scalar(
                select(SupportTicket.closed).where(SupportTicket.id == ticket.id)
            )
            bodies = await check.scalars(
                select(SupportMessage.body)
                .where(SupportMessage.ticket_id == ticket.id)
                .order_by(SupportMessage.id)
            )
            assert list(bodies) == (["Question"] if sent else ["Question", "Reply"])
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(User).where(User.id.in_([customer.id, owner.id])))
            await cleanup.commit()

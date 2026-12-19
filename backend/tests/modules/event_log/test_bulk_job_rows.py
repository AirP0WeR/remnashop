from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.bulk_jobs import BULK_JOB_ID
from app.core.db.models import EventOutboxEntry
from app.core.db.uow import UnitOfWork
from app.core.event_bus import EventBus
from app.core.events import EventCategory
from app.core.outbox_event_publisher import OutboxEventPublisher
from app.modules.auth.events import LoginFailedEvent
from app.modules.event_log.dto import EventLogEntryDto
from app.modules.event_log.outbox_repository import EventOutboxRepository
from app.modules.event_log.repository import EventLogRepository
from app.modules.event_log.tasks import process_outbox_entries_task, process_outbox_entry_task
from app.modules.event_log.usecases import ProcessOutboxEntryUseCase
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository
from tests.fakes.dispatch import RecordingDispatch
from tests.fakes.events import RecordingEventPublisher


def _use_case(
    session: AsyncSession, event_log_repository: EventLogRepository, uow: UnitOfWork
) -> ProcessOutboxEntryUseCase:
    return ProcessOutboxEntryUseCase(
        EventOutboxRepository(session),
        event_log_repository,
        EventBus(),
        uow,
        RecordingEventPublisher(),
    )


async def _outbox_row(session: AsyncSession, bulk_job_id: Optional[str] = None) -> int:
    entry = EventOutboxEntry(
        category=EventCategory.AUTH,
        event_type="LoginFailedEvent",
        occurred_at=datetime.now(timezone.utc),
        payload={"login": "someone"},
        attempts=0,
        bulk_job_id=bulk_job_id,
    )
    session.add(entry)
    await session.flush()
    return entry.id


async def test_events_inside_a_bulk_job_are_tagged(
    session: AsyncSession, event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    publisher = OutboxEventPublisher(uow, RecordingDispatch())
    token = BULK_JOB_ID.set("j1")
    try:
        await publisher.publish(LoginFailedEvent(login="tagged"))
    finally:
        BULK_JOB_ID.reset(token)
    await publisher.publish(LoginFailedEvent(login="plain"))

    rows = (await session.scalars(select(EventOutboxEntry).order_by(EventOutboxEntry.id))).all()
    assert [row.bulk_job_id for row in rows] == ["j1", None]

    for row in rows:
        await _use_case(session, event_log_repository, uow).system(row.id)
    tagged, _ = await event_log_repository.list(bulk_job_id="j1")
    plain, _ = await event_log_repository.list()
    assert [entry.payload["login"] for entry in tagged] == ["tagged"]
    assert [entry.payload["login"] for entry in plain] == ["plain"]
    assert tagged[0].bulk_job_id == "j1"
    assert plain[0].bulk_job_id is None


async def test_log_list_hides_bulk_rows_unless_asked(
    event_log_repository: EventLogRepository, user_repository: UserRepository
) -> None:
    customer = await user_repository.create(CreateUserDto(name="Bulk", telegram_id=7_771_501))
    for bulk_job_id in (None, None, "j1", "j1", "j1"):
        await event_log_repository.create(
            EventLogEntryDto(
                category=EventCategory.USER,
                event_type="UserBlockChangedEvent",
                occurred_at=datetime.now(timezone.utc),
                target_id=customer.id,
                bulk_job_id=bulk_job_id,
            )
        )

    _, plain = await event_log_repository.list()
    _, bulk = await event_log_repository.list(bulk_job_id="j1")
    _, card = await event_log_repository.list(target_id=customer.id)
    assert (plain, bulk, card) == (2, 3, 5)


async def test_old_single_entry_task_still_processes(
    session: AsyncSession, event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    outbox_id = await _outbox_row(session)

    await process_outbox_entry_task.original_func.__dishka_orig_func__(
        outbox_id, use_case=_use_case(session, event_log_repository, uow)
    )

    items, _ = await event_log_repository.list()
    assert [entry.outbox_id for entry in items] == [outbox_id]


async def test_batch_task_processes_every_entry(
    session: AsyncSession, event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    outbox_ids = [await _outbox_row(session), await _outbox_row(session)]

    await process_outbox_entries_task.original_func.__dishka_orig_func__(
        outbox_ids, use_case=_use_case(session, event_log_repository, uow)
    )

    items, _ = await event_log_repository.list()
    assert sorted(entry.outbox_id for entry in items) == outbox_ids


async def test_deleted_user_inside_a_bulk_job_is_still_anonymized(
    session: AsyncSession,
    event_log_repository: EventLogRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    customer = await user_repository.create(
        CreateUserDto(name="Jane", telegram_id=7_771_502, email="jane-bulk@example.com")
    )
    jane = {"id": customer.id, "name": "Jane", "email": "jane-bulk@example.com", "role": "USER"}
    own = await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.USER,
            event_type="SubscriptionPurchasedEvent",
            occurred_at=datetime.now(timezone.utc),
            actor_id=customer.id,
            actor_name="Jane",
            actor_email="jane-bulk@example.com",
            target_id=customer.id,
            payload={"user": jane},
        )
    )
    assert own is not None
    deletion = EventOutboxEntry(
        category=EventCategory.USER,
        event_type="UserDeletedEvent",
        occurred_at=datetime.now(timezone.utc),
        payload={"target": jane},
        attempts=0,
        bulk_job_id="j1",
    )
    session.add(deletion)
    await session.flush()

    await _use_case(session, event_log_repository, uow).system(deletion.id)

    mine = await event_log_repository.get_by_id(own.id)
    assert (mine.actor_name, mine.actor_email) == (None, None)
    (logged,), _ = await event_log_repository.list(bulk_job_id="j1")
    assert logged.payload["target"] == {"id": customer.id, "role": "USER"}

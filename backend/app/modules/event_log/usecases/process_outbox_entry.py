from typing import Any, Final, Optional

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.event_bus import EventBus
from app.core.events import StoredEvent
from app.core.ports import EventPublisher
from app.core.usecase import UseCase
from app.modules.event_log.dto import EventLogEntryDto
from app.modules.event_log.events import OutboxEntryPoisonedEvent
from app.modules.event_log.outbox_repository import (
    MAX_ATTEMPTS,
    EventOutboxRepository,
    OutboxFailure,
)
from app.modules.event_log.repository import EventLogRepository
from app.modules.users import UserDeletedEvent

_ALERT_ERROR_LENGTH: Final[int] = 255


def _snapshot_id(value: Any) -> Optional[int]:
    candidate = value.get("id") if isinstance(value, dict) else value
    return candidate if isinstance(candidate, int) and candidate > 0 else None


def _target_id(payload: dict[str, Any]) -> Optional[int]:
    # the account the entry is about: an admin's target, a customer's own
    # event, or a system event that only carries the id
    return (
        _snapshot_id(payload.get("target"))
        or _snapshot_id(payload.get("user"))
        or _snapshot_id(payload.get("user_id"))
    )


class ProcessOutboxEntryUseCase(UseCase[int, None]):
    required_permission = None

    def __init__(
        self,
        outbox_repository: EventOutboxRepository,
        event_log_repository: EventLogRepository,
        bus: EventBus,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
    ) -> None:
        self._outbox_repository = outbox_repository
        self._event_log_repository = event_log_repository
        self._bus = bus
        self._uow = uow
        self._event_publisher = event_publisher

    async def _execute(self, actor: Actor, data: int) -> None:
        try:
            async with self._uow:
                row = await self._outbox_repository.find_unprocessed_by_id(data)
                if row is None:
                    return  # already processed, gone, or locked by another processor
                await self._event_log_repository.create(
                    EventLogEntryDto(
                        category=row.category,
                        event_type=row.event_type,
                        occurred_at=row.occurred_at,
                        actor_id=row.actor_id,
                        actor_login=row.actor_login,
                        actor_name=row.actor_name,
                        actor_email=row.actor_email,
                        ip_address=row.ip_address,
                        payload=row.payload,
                        outbox_id=row.id,
                        target_id=_target_id(row.payload),
                        bulk_job_id=row.bulk_job_id,
                    )
                )
                deleted_user_id = (
                    _target_id(row.payload) if row.event_type == UserDeletedEvent.__name__ else None
                )
                if deleted_user_id is not None:
                    # in this transaction, so the deletion's entry is covered too
                    await self._event_log_repository.anonymize_user(deleted_user_id)
                    await self._outbox_repository.anonymize_user(deleted_user_id)
                error_message = await self._bus.dispatch_stored(
                    StoredEvent(
                        outbox_id=row.id,
                        category=row.category,
                        event_type=row.event_type,
                        occurred_at=row.occurred_at,
                        payload=row.payload,
                        actor_id=row.actor_id,
                        actor_login=row.actor_login,
                        actor_name=row.actor_name,
                        actor_email=row.actor_email,
                        ip_address=row.ip_address,
                    )
                )
                if error_message is not None:
                    # Handler failed. The audit row above still commits (idempotent
                    # on retry via outbox_id). Leave the row unprocessed so the next
                    # sweep re-dispatches; the attempts cap eventually stops it.
                    await self._record_failure(row.id, error_message)
                else:
                    await self._outbox_repository.mark_processed(row.id)
        except Exception as error:
            # dispatch_stored never raises, so this is a DB error that broke the
            # transaction; the failure is recorded in a fresh one so attempts
            # still counts toward the cap
            logger.exception(f"Failed to process outbox entry '{data}'")
            async with self._uow:
                await self._record_failure(data, str(error))

    async def _record_failure(self, entry_id: int, error: str) -> None:
        failure = await self._outbox_repository.record_failure(entry_id, error=error)
        if failure is not None and _just_poisoned(failure):
            await self._event_publisher.publish(
                OutboxEntryPoisonedEvent(
                    outbox_id=entry_id,
                    failed_event=failure.event_type,
                    attempts=failure.attempts,
                    # a database error carries its SQL and parameters on the lines below
                    error=error.split("\n", 1)[0][:_ALERT_ERROR_LENGTH],
                )
            )


def _just_poisoned(failure: OutboxFailure) -> bool:
    # once: a redelivered task can fail a row past the cap again. Not for its own kind,
    # or a broken notification subscriber would poison one alert after another
    return (
        failure.attempts == MAX_ATTEMPTS and failure.event_type != OutboxEntryPoisonedEvent.__name__
    )

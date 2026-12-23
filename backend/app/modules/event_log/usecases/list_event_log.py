from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission, PermissionPolicy
from app.core.usecase import UseCase
from app.modules.event_log.dto import EventLogEntryDto, ListEventLogDto
from app.modules.event_log.repository import EventLogRepository
from app.modules.event_log.staff_masking import mask_staff_data


class ListEventLogUseCase(UseCase[ListEventLogDto, tuple[list[EventLogEntryDto], int]]):
    required_permission = Permission.EVENT_LOG_VIEW

    def __init__(self, event_log_repository: EventLogRepository, uow: UnitOfWork) -> None:
        self._event_log_repository = event_log_repository
        self._uow = uow

    async def _execute(
        self, actor: Actor, data: ListEventLogDto
    ) -> tuple[list[EventLogEntryDto], int]:
        manages_staff = PermissionPolicy.has_permission(actor, Permission.ADMINS_MANAGE)
        async with self._uow:
            items, total = await self._event_log_repository.list(
                category=data.category,
                actor_id=data.actor_id,
                target_id=data.target_id,
                bulk_job_id=data.bulk_job_id,
                event_type=data.event_type,
                search=data.search,
                staff_contacts_hidden_from=None if manages_staff else actor.id,
                occurred_from=data.occurred_from,
                occurred_to=data.occurred_to,
                before_id=data.before_id,
                page=data.page,
                page_size=data.page_size,
            )
            return await mask_staff_data(self._event_log_repository, actor, items), total

import builtins
from datetime import datetime
from typing import Optional, cast

from sqlalchemy import (
    ARRAY,
    ColumnElement,
    CursorResult,
    String,
    and_,
    any_,
    delete,
    func,
    literal,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, INT32_MAX
from app.core.db.filters import in_ids, visible_rows
from app.core.db.models.event_log import EventLogEntry
from app.core.db.models.user import User
from app.core.db.user_search import user_search_filter
from app.core.dto import SERVER_OWNED_FIELDS
from app.core.enums import Role
from app.core.error_codes import ErrorCode
from app.core.events import EventCategory
from app.core.exceptions import NotFoundError
from app.modules.event_log.dto import EventLogEntryDto
from app.modules.event_log.retention import SHORT_RETENTION_EVENT_TYPES, anonymize_snapshots


def _notification_filters(
    event_types: frozenset[str], exclude_actor_id: int
) -> list[ColumnElement[bool]]:
    # an admin's own actions aren't news to them
    return [
        EventLogEntry.event_type.in_(event_types),
        or_(EventLogEntry.actor_id.is_(None), EventLogEntry.actor_id != exclude_actor_id),
    ]


def _search_filter(search: str, staff_contacts_hidden_from: Optional[int]) -> ColumnElement[bool]:
    by_contact: ColumnElement[bool] = EventLogEntry.actor_email.icontains(search, autoescape=True)
    if staff_contacts_hidden_from is not None:
        by_contact = and_(
            visible_rows(EventLogEntry.actor_id, staff_contacts_hidden_from), by_contact
        )
    filters: list[ColumnElement[bool]] = [
        EventLogEntry.actor_login.icontains(search, autoescape=True),
        EventLogEntry.actor_name.icontains(search, autoescape=True),
        by_contact,
    ]
    # snapshots carry no telegram_id/username and go stale on rename; a row reads
    # "actor → target", so the target is found too
    for person in (EventLogEntry.actor_id, EventLogEntry.target_id):
        found: ColumnElement[bool] = person.in_(select(User.id).where(user_search_filter(search)))
        if staff_contacts_hidden_from is not None:
            by_name = user_search_filter(search, include_contacts=False)
            found = or_(
                and_(visible_rows(person, staff_contacts_hidden_from), found),
                person.in_(select(User.id).where(by_name)),
            )
        filters.append(found)
    # actor_id is Integer, not BigInteger: a longer digit string would
    # make asyncpg raise NumericValueOutOfRange
    if search.isascii() and search.isdigit() and int(search) <= INT32_MAX:
        filters.append(EventLogEntry.actor_id == int(search))
    return or_(*filters)


def _bulk_job_filter(bulk_job_id: Optional[str], target_id: Optional[int]) -> ColumnElement[bool]:
    if bulk_job_id is not None:
        return EventLogEntry.bulk_job_id == bulk_job_id
    if target_id is None:
        # the general log hides bulk jobs, a customer's card shows everything about them
        return EventLogEntry.bulk_job_id.is_(None)
    return true()


class EventLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _to_dto(self, row: EventLogEntry) -> EventLogEntryDto:
        return EventLogEntryDto.model_validate(row, from_attributes=True)

    async def create(self, entry: EventLogEntryDto) -> Optional[EventLogEntryDto]:
        entry_data = entry.model_dump(exclude=set(SERVER_OWNED_FIELDS))
        stmt = (
            pg_insert(EventLogEntry)
            .values(**entry_data)
            .on_conflict_do_nothing(index_elements=["outbox_id"])
            .returning(EventLogEntry)
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        await self.session.flush()
        return self._to_dto(row) if row is not None else None

    async def delete_short_retention_before(self, cutoff: datetime, *, limit: int) -> int:
        doomed = (
            select(EventLogEntry.id)
            .where(
                EventLogEntry.event_type.in_(SHORT_RETENTION_EVENT_TYPES),
                EventLogEntry.occurred_at < cutoff,
            )
            .limit(limit)
        )
        result = await self.session.execute(
            delete(EventLogEntry).where(EventLogEntry.id.in_(doomed))
        )
        return cast(CursorResult, result).rowcount

    async def anonymize_user(self, user_id: int) -> None:
        # the deleted customer's own entries lose who-and-where, every entry
        # about them loses the identifying parts of their snapshot
        await self.session.execute(
            update(EventLogEntry)
            .where(EventLogEntry.actor_id == user_id)
            .values(actor_login=None, actor_name=None, actor_email=None, ip_address=None)
            # rows loaded in this session (the outbox entry being processed) keep their values
            .execution_options(synchronize_session=False)
        )
        await anonymize_snapshots(
            self.session,
            EventLogEntry,
            user_id,
            or_(EventLogEntry.actor_id == user_id, EventLogEntry.target_id == user_id),
        )

    async def last_occurred_by_payload_value(
        self, event_types: frozenset[str], key: str, values: builtins.list[str]
    ) -> dict[tuple[str, str], datetime]:
        """Newest occurred_at per (event type, payload[key]) among the given values."""
        value = EventLogEntry.payload[key].astext
        stmt = (
            select(EventLogEntry.event_type, value, func.max(EventLogEntry.occurred_at))
            .where(
                EventLogEntry.event_type.in_(event_types),
                value == any_(literal(values, ARRAY(String))),
            )
            .group_by(EventLogEntry.event_type, value)
        )
        rows = (await self.session.execute(stmt)).all()
        return {(event_type, name): at for event_type, name, at in rows}

    async def get_by_id(self, entry_id: int) -> EventLogEntryDto:
        row = await self.session.get(EventLogEntry, entry_id)
        if row is None:
            raise NotFoundError(
                f"Event log entry '{entry_id}' not found",
                code=ErrorCode.EVENT_LOG_ENTRY_NOT_FOUND,
            )
        return self._to_dto(row)

    async def list(
        self,
        *,
        category: Optional[EventCategory] = None,
        actor_id: Optional[int] = None,
        target_id: Optional[int] = None,
        bulk_job_id: Optional[str] = None,
        event_type: Optional[str] = None,
        search: Optional[str] = None,
        staff_contacts_hidden_from: Optional[int] = None,
        occurred_from: Optional[datetime] = None,
        occurred_to: Optional[datetime] = None,
        before_id: Optional[int] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> tuple[list[EventLogEntryDto], int]:
        filters: list[ColumnElement[bool]] = []
        if category is not None:
            filters.append(EventLogEntry.category == category)
        if actor_id is not None:
            filters.append(EventLogEntry.actor_id == actor_id)
        if target_id is not None:
            filters.append(EventLogEntry.target_id == target_id)
        filters.append(_bulk_job_filter(bulk_job_id, target_id))
        if event_type is not None:
            filters.append(EventLogEntry.event_type == event_type)
        if search:
            filters.append(_search_filter(search, staff_contacts_hidden_from))
        if occurred_from is not None:
            filters.append(EventLogEntry.occurred_at >= occurred_from)
        if occurred_to is not None:
            filters.append(EventLogEntry.occurred_at < occurred_to)
        if before_id is not None:
            # same (occurred_at, id) order as the listing: ids follow outbox processing,
            # not occurred_at, so the id alone isn't a cursor
            cursor_at = (
                select(EventLogEntry.occurred_at)
                .where(EventLogEntry.id == before_id)
                .scalar_subquery()
            )
            filters.append(
                or_(
                    EventLogEntry.occurred_at < cursor_at,
                    and_(EventLogEntry.occurred_at == cursor_at, EventLogEntry.id < before_id),
                )
            )

        count_stmt = select(func.count()).select_from(EventLogEntry).where(*filters)
        total = await self.session.scalar(count_stmt)

        stmt = (
            select(EventLogEntry)
            .where(*filters)
            .order_by(EventLogEntry.occurred_at.desc(), EventLogEntry.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.scalars(stmt)).all()

        return [self._to_dto(row) for row in rows], int(total or 0)

    async def roles_of(self, user_ids: builtins.set[int]) -> dict[int, Role]:
        if not user_ids:
            return {}
        rows = await self.session.execute(
            select(User.id, User.role).where(in_ids(User.id, builtins.list(user_ids)))
        )
        return dict(rows.tuples().all())

    async def list_notifications(
        self,
        *,
        event_types: frozenset[str],
        exclude_actor_id: int,
        limit: int,
        after: Optional[datetime] = None,
    ) -> builtins.list[EventLogEntryDto]:
        filters = _notification_filters(event_types, exclude_actor_id)
        if after is not None:
            filters.append(EventLogEntry.occurred_at > after)
        stmt = (
            select(EventLogEntry)
            .where(*filters)
            .order_by(EventLogEntry.occurred_at.desc(), EventLogEntry.id.desc())
            .limit(limit)
        )
        return [self._to_dto(row) for row in (await self.session.scalars(stmt))]

    async def count_notifications_since(
        self,
        *,
        event_types: frozenset[str],
        exclude_actor_id: int,
        since: Optional[datetime],
        limit: int,
    ) -> int:
        # capped: an admin who hasn't opened the bell in months would count
        # millions of rows on every poll, and the badge shows "9+" anyway
        filters = _notification_filters(event_types, exclude_actor_id)
        if since is not None:
            filters.append(EventLogEntry.occurred_at > since)
        capped = select(EventLogEntry.id).where(*filters).limit(limit).subquery()
        return await self.session.scalar(select(func.count()).select_from(capped)) or 0

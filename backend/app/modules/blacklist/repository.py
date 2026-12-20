from collections.abc import Callable, Iterable, Mapping
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    SQLColumnExpression,
    Text,
    any_,
    func,
    literal,
    not_,
    or_,
    select,
    union_all,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, undefer

from app.core.db.errors import constraint_name
from app.core.db.models.blacklist import Blacklist
from app.core.db.models.blacklist_settings import BlacklistSettings
from app.core.db.models.blacklist_source import BlacklistSource
from app.core.db.singleton import SINGLETON_ID, get_or_create_singleton
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError
from app.core.utils.email import alias_domains, canonical_email
from app.core.utils.time import datetime_now
from app.modules.blacklist.dto import (
    AddBlacklistSourceDto,
    BlacklistDto,
    BlacklistKind,
    BlacklistOriginDto,
    BlacklistOriginsDto,
    BlacklistSettingsDto,
    BlacklistSourceDto,
    ParsedSourceList,
    UpdateBlacklistSettingsDto,
)
from app.modules.blacklist.normalize import normalize_identity, removal_key


def _without(
    items: SQLColumnExpression[Any], excluded: SQLColumnExpression[Any]
) -> ColumnElement[Any]:
    item = func.unnest(items).table_valued("item", with_ordinality="position").render_derived()
    # correlated by hand: a FROM blacklist of its own would read the statement's
    # snapshot, not the row a parallel writer has just committed
    excluded_items = select(func.unnest(excluded)).correlate(Blacklist)
    return func.array(
        select(item.c.item)
        .where(item.c.item.not_in(excluded_items))
        .order_by(item.c.position)
        .scalar_subquery()
    )


class BlacklistRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _get_or_create_row(self) -> Blacklist:
        return await get_or_create_singleton(
            self.session, Blacklist, SINGLETON_ID, blocked_telegram_ids=[], blocked_emails=[]
        )

    def _to_source_dto(self, row: BlacklistSource) -> BlacklistSourceDto:
        return BlacklistSourceDto(
            id=row.id,
            url=row.url,
            name=row.name,
            enabled=row.enabled,
            entries_count=row.entries_count,
            last_synced_at=row.last_synced_at,
            last_error=row.last_error,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _to_settings_dto(self, row: Optional[BlacklistSettings]) -> BlacklistSettingsDto:
        if row is None:
            return BlacklistSettingsDto()
        return BlacklistSettingsDto.model_validate(row, from_attributes=True)

    async def get_settings(self) -> BlacklistSettingsDto:
        return self._to_settings_dto(await self.session.get(BlacklistSettings, SINGLETON_ID))

    async def update_settings(self, data: UpdateBlacklistSettingsDto) -> BlacklistSettingsDto:
        row = await get_or_create_singleton(self.session, BlacklistSettings, SINGLETON_ID)
        row.subscription_action = data.subscription_action
        await self.session.flush()
        await self.session.refresh(row)
        return self._to_settings_dto(row)

    async def get_blacklist(self) -> BlacklistDto:
        row = await self.session.get(Blacklist, SINGLETON_ID)
        if row is None:
            return BlacklistDto()
        return BlacklistDto(
            telegram_ids=list(row.blocked_telegram_ids), emails=list(row.blocked_emails)
        )

    async def add_entry(self, kind: BlacklistKind, value: str) -> bool:
        return await self.add_entries({kind: [value]})

    async def remove_entry(self, kind: BlacklistKind, value: str) -> bool:
        return await self.remove_entries({kind: [value]})

    async def add_entries(self, values: Mapping[BlacklistKind, Iterable[str]]) -> bool:
        entries = self._entry_arrays(values, normalize_identity)
        if not entries:
            return False
        await self._get_or_create_row()
        # one statement: parallel writers each see the other's committed entries
        result = await self.session.execute(
            update(Blacklist)
            .where(
                Blacklist.id == SINGLETON_ID,
                or_(*(not_(items.contained_by(column)) for column, items in entries)),
            )
            .values({column: column.concat(_without(items, column)) for column, items in entries})
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def remove_entries(self, values: Mapping[BlacklistKind, Iterable[str]]) -> bool:
        entries = self._entry_arrays(values, removal_key)
        if not entries:
            return False
        result = await self.session.execute(
            update(Blacklist)
            .where(
                Blacklist.id == SINGLETON_ID,
                or_(*(items.overlap(column) for column, items in entries)),
            )
            .values({column: _without(column, items) for column, items in entries})
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    def _entry_arrays(
        self,
        values: Mapping[BlacklistKind, Iterable[str]],
        normalize: Callable[[BlacklistKind, str], Optional[str]],
    ) -> list[tuple[InstrumentedAttribute[Any], ColumnElement[Any]]]:
        entries: list[tuple[InstrumentedAttribute[Any], ColumnElement[Any]]] = []
        for kind, raw in values.items():
            normalized = dict.fromkeys(
                key for value in raw if (key := normalize(kind, value)) is not None
            )
            if not normalized:
                continue
            if kind is BlacklistKind.TELEGRAM_ID:
                ids = [int(value) for value in normalized]
                entries.append((Blacklist.blocked_telegram_ids, literal(ids, ARRAY(BigInteger))))
            else:
                entries.append((Blacklist.blocked_emails, literal(list(normalized), ARRAY(Text))))
        return entries

    async def list_sources(self) -> list[BlacklistSourceDto]:
        rows = (
            await self.session.execute(select(BlacklistSource).order_by(BlacklistSource.id))
        ).scalars()
        return [self._to_source_dto(r) for r in rows]

    async def find_source(self, source_id: int) -> Optional[BlacklistSourceDto]:
        row = await self.session.get(BlacklistSource, source_id)
        return self._to_source_dto(row) if row else None

    async def add_source(self, data: AddBlacklistSourceDto) -> BlacklistSourceDto:
        row = BlacklistSource(
            url=data.url, name=data.name, blocked_telegram_ids=[], blocked_emails=[]
        )
        self.session.add(row)
        try:
            await self.session.flush()
        except IntegrityError as error:
            if constraint_name(error) != "ux_blacklist_sources_url":
                raise
            raise ConflictError(
                f"Blacklist source '{data.url}' already exists",
                code=ErrorCode.BLACKLIST_SOURCE_EXISTS,
            ) from error
        return self._to_source_dto(row)

    async def remove_source(self, source_id: int) -> bool:
        row = await self.session.get(BlacklistSource, source_id)
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True

    async def set_source_enabled(
        self, source_id: int, enabled: bool
    ) -> Optional[BlacklistSourceDto]:
        row = await self.session.get(BlacklistSource, source_id)
        if row is None:
            return None
        row.enabled = enabled
        await self.session.flush()
        await self.session.refresh(row)
        return self._to_source_dto(row)

    async def replace_source_lists(
        self, source_id: int, parsed: ParsedSourceList, *, error: Optional[str]
    ) -> None:
        row = await self.session.get(BlacklistSource, source_id)
        if row is None:
            return
        row.blocked_telegram_ids = list(parsed.telegram_ids)
        row.blocked_emails = list(parsed.emails)
        row.entries_count = len(parsed.telegram_ids) + len(parsed.emails)
        row.last_synced_at = datetime_now()
        row.last_error = error
        await self.session.flush()

    async def mark_source_error(self, source_id: int, error: str) -> None:
        row = await self.session.get(BlacklistSource, source_id)
        if row is None:
            return
        row.last_synced_at = datetime_now()
        row.last_error = error
        await self.session.flush()

    async def is_blacklisted_telegram_id(self, telegram_id: int) -> bool:
        manual = select(Blacklist.id).where(any_(Blacklist.blocked_telegram_ids) == telegram_id)
        sources = select(BlacklistSource.id).where(
            BlacklistSource.enabled.is_(True),
            any_(BlacklistSource.blocked_telegram_ids) == telegram_id,
        )
        return bool(await self.session.scalar(select(or_(manual.exists(), sources.exists()))))

    async def is_blacklisted_email(self, email: str) -> bool:
        normalized = normalize_identity(BlacklistKind.EMAIL, email)
        if normalized is None:
            return False
        target = canonical_email(normalized)
        # aliases only fold within a domain group, so the rest never has to leave the database
        blocked = union_all(
            select(func.unnest(Blacklist.blocked_emails).label("email")),
            select(func.unnest(BlacklistSource.blocked_emails).label("email")).where(
                BlacklistSource.enabled.is_(True)
            ),
        ).subquery()
        domains = alias_domains(normalized.rpartition("@")[2])
        candidates = await self.session.scalars(
            select(blocked.c.email).where(
                func.split_part(blocked.c.email, "@", 2).in_(sorted(domains))
            )
        )
        return any(canonical_email(candidate) == target for candidate in candidates)

    async def all_blocked_identities(self) -> tuple[set[int], set[str]]:
        manual = await self.session.get(Blacklist, SINGLETON_ID)
        ids: set[int] = set(manual.blocked_telegram_ids) if manual else set()
        emails: set[str] = set(manual.blocked_emails) if manual else set()
        rows = (
            await self.session.execute(
                select(BlacklistSource)
                .options(
                    undefer(BlacklistSource.blocked_telegram_ids),
                    undefer(BlacklistSource.blocked_emails),
                )
                .where(BlacklistSource.enabled.is_(True))
            )
        ).scalars()
        for row in rows:
            ids.update(row.blocked_telegram_ids)
            emails.update(row.blocked_emails)
        return ids, emails

    async def identity_origins(self) -> BlacklistOriginsDto:
        origins = BlacklistOriginsDto()
        manual = await self.session.get(Blacklist, SINGLETON_ID)
        lists: list[tuple[BlacklistOriginDto, list[int], list[str]]] = []
        if manual:
            lists.append((BlacklistOriginDto(), manual.blocked_telegram_ids, manual.blocked_emails))
        rows = (
            await self.session.execute(
                select(BlacklistSource)
                .options(
                    undefer(BlacklistSource.blocked_telegram_ids),
                    undefer(BlacklistSource.blocked_emails),
                )
                .where(BlacklistSource.enabled.is_(True))
                .order_by(BlacklistSource.id)
            )
        ).scalars()
        for row in rows:
            origin = BlacklistOriginDto(source_id=row.id, source_name=row.name or row.url)
            lists.append((origin, row.blocked_telegram_ids, row.blocked_emails))
        for origin, telegram_ids, emails in lists:
            for telegram_id in telegram_ids:
                origins.telegram_ids.setdefault(telegram_id, []).append(origin)
            for email in emails:
                origins.emails.setdefault(email, []).append(origin)
        return origins

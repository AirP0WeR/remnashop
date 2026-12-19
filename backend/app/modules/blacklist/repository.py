from typing import Any, Optional, Union

from sqlalchemy import any_, func, not_, or_, select, union_all, update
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
        normalized = normalize_identity(kind, value)
        if normalized is None:
            return False
        await self._get_or_create_row()
        column, item = self._entry_column(kind, normalized)
        # one statement: parallel writers each see the other's committed entry
        result = await self.session.execute(
            update(Blacklist)
            .where(Blacklist.id == SINGLETON_ID, not_(any_(column) == item))
            .values({column: func.array_append(column, item)})
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def remove_entry(self, kind: BlacklistKind, value: str) -> bool:
        normalized = removal_key(kind, value)
        if normalized is None:
            return False
        column, item = self._entry_column(kind, normalized)
        result = await self.session.execute(
            update(Blacklist)
            .where(Blacklist.id == SINGLETON_ID, any_(column) == item)
            .values({column: func.array_remove(column, item)})
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    def _entry_column(
        self, kind: BlacklistKind, normalized: str
    ) -> tuple[InstrumentedAttribute[Any], Union[int, str]]:
        if kind is BlacklistKind.TELEGRAM_ID:
            return Blacklist.blocked_telegram_ids, int(normalized)
        return Blacklist.blocked_emails, normalized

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

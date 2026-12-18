import time
from collections.abc import Awaitable, Callable
from typing import Any, Final, Optional, TypeVar, cast

from dishka import Provider, Scope, provide
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import Locale
from app.modules.legal import LegalDocumentDto, LegalRepository
from app.modules.plans import PlanDto, PlanRepository
from app.modules.pricing import CurrencyRateTable, PricingRepository, PricingSettingsDto
from app.modules.referrals import ReferralRepository, ReferralSettingsDto
from app.modules.saved_methods import SavedMethodRepository
from app.modules.settings import (
    AccessSettingsDto,
    BotCommandDto,
    BotRequirementsDto,
    CabinetAuthSettingsDto,
    SettingsRepository,
    ShopSettingsDto,
)
from app.modules.translations import TranslationRepository

T = TypeVar("T")
# how late a dashboard change to these settings may reach the bot
_TTL_S: Final[float] = 10.0


class SettingsSnapshotCache:
    """Rows every update or menu reads and the dashboard rarely changes (settings,
    rates, locales, legal documents, plans) were most of a /start's database round
    trips; the bot keeps each for a few seconds per process."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[float, Any]] = {}

    async def get(self, key: str, load: Callable[[], Awaitable[T]]) -> T:
        now = time.monotonic()
        entry = self._entries.get(key)
        if entry is not None and entry[0] > now:
            return cast(T, entry[1])
        value = await load()
        self._entries[key] = (now + _TTL_S, value)
        return value


class CachedSettingsRepository(SettingsRepository):
    def __init__(self, session: AsyncSession, cache: SettingsSnapshotCache) -> None:
        super().__init__(session)
        self._cache = cache

    async def get_shop_settings(self) -> ShopSettingsDto:
        return await self._cache.get("shop", super().get_shop_settings)

    async def get_access_settings(self) -> AccessSettingsDto:
        return await self._cache.get("access", super().get_access_settings)

    async def get_bot_requirements(self) -> BotRequirementsDto:
        return await self._cache.get("bot_requirements", super().get_bot_requirements)

    async def list_bot_commands(self) -> list[BotCommandDto]:
        # a copy: the caller may reorder the list it gets
        return list(await self._cache.get("bot_commands", super().list_bot_commands))

    async def get_cabinet_auth_settings(self) -> CabinetAuthSettingsDto:
        return await self._cache.get("cabinet_auth", super().get_cabinet_auth_settings)


class CachedReferralRepository(ReferralRepository):
    def __init__(self, session: AsyncSession, cache: SettingsSnapshotCache) -> None:
        super().__init__(session)
        self._cache = cache

    async def get_settings(self) -> ReferralSettingsDto:
        return await self._cache.get("referral", super().get_settings)


class CachedPricingRepository(PricingRepository):
    def __init__(self, session: AsyncSession, cache: SettingsSnapshotCache) -> None:
        super().__init__(session)
        self._cache = cache

    async def get_settings(self) -> PricingSettingsDto:
        return await self._cache.get("pricing", super().get_settings)

    async def get_rate_table(self) -> CurrencyRateTable:
        return await self._cache.get("rate_table", super().get_rate_table)


class CachedTranslationRepository(TranslationRepository):
    def __init__(self, session: AsyncSession, cache: SettingsSnapshotCache) -> None:
        super().__init__(session)
        self._cache = cache

    async def list_active_locales(self) -> list[Locale]:
        return list(await self._cache.get("active_locales", super().list_active_locales))

    async def find_default_locale(self) -> Optional[Locale]:
        return await self._cache.get("default_locale", super().find_default_locale)


class CachedLegalRepository(LegalRepository):
    def __init__(self, session: AsyncSession, cache: SettingsSnapshotCache) -> None:
        super().__init__(session)
        self._cache = cache

    async def documents_version(self) -> str:
        return await self._cache.get("legal_version", super().documents_version)

    async def list_documents(self) -> list[LegalDocumentDto]:
        return list(await self._cache.get("legal_documents", super().list_documents))


class CachedPlanRepository(PlanRepository):
    """The plan lists only; a single plan (checkout, renewal) is read fresh."""

    def __init__(self, session: AsyncSession, cache: SettingsSnapshotCache) -> None:
        super().__init__(session)
        self._cache = cache

    async def list_all(self) -> list[PlanDto]:
        return list(await self._cache.get("plans", super().list_all))

    async def list_active(self) -> list[PlanDto]:
        return [plan for plan in await self.list_all() if plan.is_active]

    async def list_by_ids(self, plan_ids: list[int]) -> list[PlanDto]:
        wanted = set(plan_ids)
        return [plan for plan in await self.list_all() if plan.id in wanted]


class CachedSavedMethodRepository(SavedMethodRepository):
    def __init__(self, session: AsyncSession, cache: SettingsSnapshotCache) -> None:
        super().__init__(session)
        self._cache = cache

    async def shop_has_any(self) -> bool:
        return await self._cache.get("saved_methods", super().shop_has_any)


class SettingsCacheProvider(Provider):
    """Registered after the module providers in the bot's container only: api
    and worker keep reading these rows fresh."""

    settings_snapshot_cache = provide(SettingsSnapshotCache, scope=Scope.APP)

    @provide(scope=Scope.REQUEST)
    def settings_repository(
        self, session: AsyncSession, cache: SettingsSnapshotCache
    ) -> SettingsRepository:
        return CachedSettingsRepository(session, cache)

    @provide(scope=Scope.REQUEST)
    def referral_repository(
        self, session: AsyncSession, cache: SettingsSnapshotCache
    ) -> ReferralRepository:
        return CachedReferralRepository(session, cache)

    @provide(scope=Scope.REQUEST)
    def pricing_repository(
        self, session: AsyncSession, cache: SettingsSnapshotCache
    ) -> PricingRepository:
        return CachedPricingRepository(session, cache)

    @provide(scope=Scope.REQUEST)
    def translation_repository(
        self, session: AsyncSession, cache: SettingsSnapshotCache
    ) -> TranslationRepository:
        return CachedTranslationRepository(session, cache)

    @provide(scope=Scope.REQUEST)
    def legal_repository(
        self, session: AsyncSession, cache: SettingsSnapshotCache
    ) -> LegalRepository:
        return CachedLegalRepository(session, cache)

    @provide(scope=Scope.REQUEST)
    def plan_repository(
        self, session: AsyncSession, cache: SettingsSnapshotCache
    ) -> PlanRepository:
        return CachedPlanRepository(session, cache)

    @provide(scope=Scope.REQUEST)
    def saved_method_repository(
        self, session: AsyncSession, cache: SettingsSnapshotCache
    ) -> SavedMethodRepository:
        return CachedSavedMethodRepository(session, cache)

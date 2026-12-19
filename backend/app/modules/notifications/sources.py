import time
from typing import Final, Optional

from app.core.db.uow import UnitOfWork
from app.modules.notifications.render import NotificationRenderer
from app.modules.settings import SettingsRepository
from app.modules.translations import TranslationRepository


class BotTokenSource:
    def __init__(self, settings_repository: SettingsRepository, uow: UnitOfWork) -> None:
        self._settings_repository = settings_repository
        self._uow = uow

    async def get_bot_token(self) -> tuple[Optional[str], Optional[str]]:
        async with self._uow:
            settings = await self._settings_repository.get_bot_settings()
        token = settings.token.get_secret_value() if settings.token is not None else None
        return token, settings.proxy


# translations fingerprint -> renderer: compiling every locale's translations costs ~300 ms
# of CPU, and the texts rarely change between two notifications
_RENDERERS: Final[dict[str, NotificationRenderer]] = {}
# the fingerprint hashes every text, a few ms a call: the cabinet's feed asks for the
# renderer once a minute per open tab, so a translation edit may take this long to apply
_RECHECK_AFTER_S: Final[float] = 10.0
_RECHECK_AT: Final[list[float]] = [0.0]


class NotificationRendererFactory:
    def __init__(self, translation_repository: TranslationRepository, uow: UnitOfWork) -> None:
        self._translation_repository = translation_repository
        self._uow = uow

    async def build(self) -> NotificationRenderer:
        now = time.monotonic()
        if _RENDERERS and now < _RECHECK_AT[0]:
            return next(iter(_RENDERERS.values()))
        async with self._uow:
            key = await self._translation_repository.fluent_fingerprint()
            renderer = _RENDERERS.get(key)
            if renderer is not None:
                _RECHECK_AT[0] = now + _RECHECK_AFTER_S
                return renderer
            locales = await self._translation_repository.list_active_locales()
            texts = await self._translation_repository.get_fluent_text_by_locale(locales)
            default_locale = await self._translation_repository.get_default_locale()
            # an edit committed between the reads would file these texts under the
            # old fingerprint, which a later reset to that state would hit
            unchanged = await self._translation_repository.fluent_fingerprint() == key
        renderer = NotificationRenderer(texts, default_locale=default_locale)
        if unchanged:
            # only the current texts are worth keeping
            _RENDERERS.clear()
            _RENDERERS[key] = renderer
            _RECHECK_AT[0] = now + _RECHECK_AFTER_S
        return renderer

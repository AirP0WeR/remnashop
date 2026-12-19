from app.core.db.uow import UnitOfWork
from app.modules.settings.dto import AppearanceSettingsDto, AppearanceTarget
from app.modules.settings.repository import SettingsRepository


class GetPublicAppearanceUseCase:
    def __init__(self, settings_repository: SettingsRepository, uow: UnitOfWork) -> None:
        self._settings_repository = settings_repository
        self._uow = uow

    async def execute(self, target: AppearanceTarget) -> AppearanceSettingsDto:
        async with self._uow:
            settings = await self._settings_repository.get_appearance_settings(target)
        if settings.theme_enabled:
            return settings
        # switched off: kept for the owner, served to no one
        return settings.model_copy(update={"theme_colors": {}, "custom_css": None})

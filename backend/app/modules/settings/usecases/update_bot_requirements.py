from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.events import changed_fields
from app.core.exceptions import ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings.dto import BotRequirementsDto, UpdateBotRequirementsDto
from app.modules.settings.events import BotRequirementsChangedEvent
from app.modules.settings.repository import SettingsRepository
from app.modules.settings.telegram_status import ensure_channel_accessible


class UpdateBotRequirementsUseCase(UseCase[UpdateBotRequirementsDto, BotRequirementsDto]):
    required_permission = Permission.BOT_REQUIREMENTS_MANAGE

    def __init__(
        self,
        settings_repository: SettingsRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
    ) -> None:
        self._settings_repository = settings_repository
        self._uow = uow
        self._event_publisher = event_publisher

    async def _execute(self, actor: Actor, data: UpdateBotRequirementsDto) -> BotRequirementsDto:
        if data.channel_required:
            async with self._uow:
                bot = await self._settings_repository.get_bot_settings()
                saved = await self._settings_repository.get_bot_requirements()
            kept = {"channel_id", "channel_url"} - data.channel_fields_set
            channel_id = saved.channel_id if "channel_id" in kept else data.channel_id
            channel_url = saved.channel_url if "channel_url" in kept else data.channel_url
            if channel_id is None or not channel_url:
                raise ValidationError(
                    "Channel id and URL are required", code=ErrorCode.BOT_REQUIREMENTS_INCOMPLETE
                )
            # outside the transaction: the network call must not hold a connection
            await ensure_channel_accessible(bot, channel_id)

        async with self._uow:
            before = await self._settings_repository.get_bot_requirements()
            settings = await self._settings_repository.update_bot_requirements(data)
            await self._event_publisher.publish(
                BotRequirementsChangedEvent(
                    actor=actor,
                    changed_fields=changed_fields(
                        before, settings, BotRequirementsDto.model_fields.keys() & vars(data)
                    ),
                )
            )
        logger.info(f"{actor.log} Updated bot requirements")
        return settings

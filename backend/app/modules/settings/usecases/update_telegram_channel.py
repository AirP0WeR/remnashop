from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.events import changed_fields
from app.core.exceptions import ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings.dto import BotRequirementsDto, UpdateTelegramChannelDto
from app.modules.settings.events import BotRequirementsChangedEvent
from app.modules.settings.repository import SettingsRepository
from app.modules.settings.telegram_status import ensure_channel_accessible


class UpdateTelegramChannelUseCase(UseCase[UpdateTelegramChannelDto, BotRequirementsDto]):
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

    async def _execute(self, actor: Actor, data: UpdateTelegramChannelDto) -> BotRequirementsDto:
        async with self._uow:
            bot = await self._settings_repository.get_bot_settings()
            saved = await self._settings_repository.get_bot_requirements()
        # outside the transaction: the network call must not hold a connection
        if data.channel_id is not None and data.channel_id != saved.channel_id:
            await ensure_channel_accessible(bot, data.channel_id)

        async with self._uow:
            before = await self._settings_repository.get_bot_requirements()
            if before.channel_required and (data.channel_id is None or not data.channel_url):
                raise ValidationError(
                    "The channel is required to use the bot",
                    code=ErrorCode.TELEGRAM_CHANNEL_IN_USE,
                )
            settings = await self._settings_repository.update_telegram_channel(data)
            await self._event_publisher.publish(
                BotRequirementsChangedEvent(
                    actor=actor, changed_fields=changed_fields(before, settings, vars(data))
                )
            )
        logger.info(f"{actor.log} Updated the Telegram channel")
        return settings

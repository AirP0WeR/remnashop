from dataclasses import replace

from loguru import logger

from app.core.config import AppConfig
from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.broadcasts.dto import SendTestBroadcastDto
from app.modules.broadcasts.recipient_repository import BroadcastRecipientRepository
from app.modules.broadcasts.referral import cabinet_links_allowed, referral_link_bases
from app.modules.broadcasts.render import BroadcastRenderer, outgoing_media
from app.modules.broadcasts.repository import BroadcastRepository
from app.modules.broadcasts.telegram_api import (
    SendOutcome,
    TelegramClientFactory,
    send_broadcast_message,
)
from app.modules.broadcasts.validation import promocode_is_usable
from app.modules.promocodes import PromocodeRepository
from app.modules.referrals import ReferralRepository
from app.modules.settings import SettingsRepository
from app.modules.users import UserDto


class SendTestBroadcastUseCase(UseCase[SendTestBroadcastDto, None, UserDto]):
    required_permission = Permission.BROADCASTS_TEST_SEND

    def __init__(
        self,
        broadcast_repository: BroadcastRepository,
        recipient_repository: BroadcastRecipientRepository,
        settings_repository: SettingsRepository,
        promocode_repository: PromocodeRepository,
        referral_repository: ReferralRepository,
        client_factory: TelegramClientFactory,
        config: AppConfig,
        uow: UnitOfWork,
    ) -> None:
        self._broadcast_repository = broadcast_repository
        self._recipient_repository = recipient_repository
        self._settings_repository = settings_repository
        self._promocode_repository = promocode_repository
        self._referral_repository = referral_repository
        self._client_factory = client_factory
        self._config = config
        self._uow = uow

    async def _execute(self, actor: UserDto, data: SendTestBroadcastDto) -> None:
        async with self._uow:
            broadcast = await self._broadcast_repository.get_by_id(data.broadcast_id)
            # the delivery first: an email-only broadcast has no Telegram test to link for
            if not broadcast.sends_telegram:
                raise ValidationError(
                    "A test send needs Telegram delivery", code=ErrorCode.BROADCAST_DELIVERY_INVALID
                )
            if actor.telegram_id is None:
                raise ValidationError(
                    "No Telegram linked", code=ErrorCode.BROADCAST_TEST_NO_TELEGRAM
                )
            bot = await self._settings_repository.get_bot_settings()
            zone = (await self._settings_repository.get_shop_settings()).zone
            contexts = await self._recipient_repository.recipient_contexts([actor.id])
            code = (
                await promocode_is_usable(self._promocode_repository, broadcast.promocode_id)
                if broadcast.promocode_id is not None
                else None
            )
            cabinet_allowed = await cabinet_links_allowed(
                broadcast, self._referral_repository, self._settings_repository
            )
        if bot.token is None:
            raise ValidationError(
                "Bot token is not set", code=ErrorCode.BROADCAST_BOT_NOT_CONFIGURED
            )
        message = BroadcastRenderer(
            broadcast,
            promocode_code=code,
            zone=zone,
            referral_bases=await referral_link_bases(
                cabinet_allowed, bot, self._config.cabinet.url
            ),
        ).render(replace(contexts[actor.id], language=data.locale), datetime_now())
        media = outgoing_media(self._config.media_dir, broadcast)
        try:
            async with self._client_factory.open(bot.token.get_secret_value(), bot.proxy) as client:
                result = await send_broadcast_message(
                    client,
                    actor.telegram_id,
                    message.text,
                    message.reply_markup,
                    media,
                )
        except FileNotFoundError as error:
            raise ValidationError(
                "Media file is missing", code=ErrorCode.BROADCAST_TEST_FAILED
            ) from error
        if result.outcome is not SendOutcome.SENT:
            logger.warning(
                f"{actor.log} Test broadcast '{data.broadcast_id}' refused: {result.error}"
            )
            raise ValidationError(
                f"Telegram refused: {result.error}", code=ErrorCode.BROADCAST_TEST_FAILED
            )
        logger.info(f"{actor.log} Sent test broadcast '{data.broadcast_id}'")

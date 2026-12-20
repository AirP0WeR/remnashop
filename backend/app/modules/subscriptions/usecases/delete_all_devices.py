from datetime import timedelta

from remnapy import RemnawaveSDK

from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.settings import SettingsRepository
from app.modules.subscriptions.dto import SubscriptionRefDto
from app.modules.subscriptions.eligibility import get_owned_live_target
from app.modules.subscriptions.link_reissue import reissue_link
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.reset_cooldown import claim_reset
from app.modules.users import UserDto


class DeleteAllDevicesUseCase(UseCase[SubscriptionRefDto, None, UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        remnawave_sdk: RemnawaveSDK,
        settings_repository: SettingsRepository,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._remnawave_sdk = remnawave_sdk
        self._settings_repository = settings_repository
        self._uow = uow

    async def _execute(self, actor: UserDto, data: SubscriptionRefDto) -> None:
        async with self._uow:
            shop_settings = await self._settings_repository.get_shop_settings()
            if not shop_settings.device_all_reset_enabled:
                raise ValidationError(
                    "All devices reset is disabled", code=ErrorCode.DEVICE_RESET_DISABLED
                )

            subscription = await get_owned_live_target(
                self._subscription_repository, data.subscription_id, actor.id
            )

            previous = await claim_reset(
                self._subscription_repository,
                subscription.id,
                "device_all_reset_at",
                timedelta(hours=shop_settings.device_all_reset_cooldown_hours),
                datetime_now(),
            )

        try:
            await reissue_link(
                self._remnawave_sdk,
                self._subscription_repository,
                self._uow,
                subscription,
                keep_link=not shop_settings.device_all_reset_changes_link,
            )
        except Exception:
            async with self._uow:
                await self._subscription_repository.set_reset_at(
                    subscription.id, "device_all_reset_at", previous
                )
            raise

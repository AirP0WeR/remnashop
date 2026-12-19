from datetime import timedelta
from typing import Optional

from loguru import logger
from remnapy import RemnawaveSDK

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.settings import GraceSettingsDto, SettingsRepository
from app.modules.subscriptions.dto import (
    ExtendSubscriptionDto,
    SubscriptionDto,
    UpdateSubscriptionDto,
)
from app.modules.subscriptions.eligibility import (
    get_manageable_subscription,
    lock_live_subscription,
    subscription_owner,
)
from app.modules.subscriptions.events import SubscriptionEditedEvent
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.panel import panel_update, restore, revert_panel_to_owner
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users import UserRepository


class ExtendSubscriptionUseCase(UseCase[ExtendSubscriptionDto, SubscriptionDto]):
    """Call outside an open unit of work: a caller's rollback can't undo the panel push."""

    required_permission = Permission.SUBSCRIPTIONS_UPDATE

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        remnawave_sdk: RemnawaveSDK,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
        lifecycle_service: SubscriptionLifecycleService,
        settings_repository: SettingsRepository,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._remnawave_sdk = remnawave_sdk
        self._event_publisher = event_publisher
        self._uow = uow
        self._lifecycle_service = lifecycle_service
        self._settings_repository = settings_repository

    async def _execute(self, actor: Actor, data: ExtendSubscriptionDto) -> SubscriptionDto:
        locked: Optional[SubscriptionDto] = None
        grace: Optional[GraceSettingsDto] = None
        pushed = False
        try:
            async with self._uow:
                await get_manageable_subscription(
                    self._subscription_repository,
                    self._user_repository,
                    actor,
                    data.subscription_id,
                )
                # counted from the locked row: a renewal that landed first stays
                locked = await lock_live_subscription(
                    self._subscription_repository, data.subscription_id
                )
                if locked.is_unlimited:
                    raise ValidationError(
                        "An unlimited subscription can't be extended",
                        code=ErrorCode.SUBSCRIPTION_UNLIMITED,
                    )
                expire_at = locked.expire_at + timedelta(days=data.days)
                # the panel refuses a past expireAt on update
                if expire_at <= datetime_now():
                    raise ValidationError(
                        "The extended expiry is still in the past",
                        code=ErrorCode.SUBSCRIPTION_EXPIRE_AT_IN_PAST,
                    )
                if locked.grace_until is not None:
                    grace = await self._settings_repository.get_grace_settings()

                subscription = await self._subscription_repository.update(
                    UpdateSubscriptionDto(subscription_id=locked.id, expire_at=expire_at)
                )
                if grace is not None:
                    subscription = await self._subscription_repository.set_grace_until(
                        subscription.id, None
                    )
                # a hand-set end: the next calendar term counts from its day
                subscription = await self._subscription_repository.set_term_anchor_day(
                    subscription.id, None
                )

                # under the row lock: a purchase or renewal racing this one waits, so
                # the absolute expiry pushed here is the row's; absolute, so a retry
                # after a rolled-back bulk extend lands on the same date
                request = (
                    restore(subscription, left_grace=grace)
                    if grace is not None
                    else panel_update(id=subscription.remnawave_user_id, expire_at=expire_at)
                )
                panel_user = await self._remnawave_sdk.users.update_user(request)
                pushed = True
                subscription = await self._lifecycle_service.sync_status(
                    subscription.id, SubscriptionStatus(panel_user.status)
                )
                await self._event_publisher.publish(
                    SubscriptionEditedEvent(
                        actor=actor,
                        target=await subscription_owner(self._user_repository, subscription),
                        action="extend",
                        subscription_id=subscription.id,
                        changed_fields=["expire_at"],
                    )
                )
        except Exception:
            if pushed and locked is not None:
                await revert_panel_to_owner(
                    self._remnawave_sdk, self._subscription_repository, self._uow, locked, grace
                )
            raise

        logger.info(f"{actor.log} Extended subscription '{subscription.id}' by {data.days} days")
        return subscription

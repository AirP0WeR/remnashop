from datetime import datetime
from typing import Optional

from loguru import logger
from remnapy import RemnawaveSDK

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.settings import SettingsRepository
from app.modules.subscriptions.dto import LiftSubscriptionHoldDto, SubscriptionDto
from app.modules.subscriptions.eligibility import (
    get_manageable_subscription,
    lock_live_subscription,
    subscription_owner,
)
from app.modules.subscriptions.events import SubscriptionHoldEvent
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.panel import drop_connections, turn_on
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users import UserRepository


class LiftSubscriptionHoldUseCase(UseCase[LiftSubscriptionHoldDto, SubscriptionDto]):
    required_permission = Permission.SUBSCRIPTIONS_HOLD_LIFT

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        settings_repository: SettingsRepository,
        remnawave_sdk: RemnawaveSDK,
        lifecycle_service: SubscriptionLifecycleService,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._settings_repository = settings_repository
        self._remnawave_sdk = remnawave_sdk
        self._lifecycle_service = lifecycle_service
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, actor: Actor, data: LiftSubscriptionHoldDto) -> SubscriptionDto:
        now = datetime_now()
        async with self._uow:
            if data.by_timer:
                subscription = await self._subscription_repository.get_by_id(data.subscription_id)
            else:
                subscription = await get_manageable_subscription(
                    self._subscription_repository,
                    self._user_repository,
                    actor,
                    data.subscription_id,
                )
            if not _liftable(subscription, data, subscription.hold_until, now):
                return subscription
            owner = await subscription_owner(self._user_repository, subscription)
            grace = await self._settings_repository.get_grace_settings()

        # a blocked customer stays off: the hold ends, their access doesn't come back
        restored = not owner.is_blocked
        if restored:
            panel_status = await turn_on(self._remnawave_sdk, subscription, grace)

        async with self._uow:
            current = await lock_live_subscription(self._subscription_repository, subscription.id)
            if _liftable(current, data, subscription.hold_until, now):
                if restored:
                    await self._lifecycle_service.sync_status(subscription.id, panel_status)
                lifted = await self._subscription_repository.clear_hold(subscription.id)
                await self._event_publisher.publish(
                    SubscriptionHoldEvent(
                        actor=actor,
                        target=owner,
                        action="lift",
                        subscription_id=subscription.id,
                        until=current.hold_until.isoformat() if current.hold_until else None,
                        reason=current.hold_reason,
                        comment=current.hold_comment,
                        restored=restored,
                        # in grace it connects again; the grace notice already asked to renew
                        expired=lifted.expire_at <= now and lifted.grace_until is None,
                    )
                )
                logger.info(f"{actor.log} Lifted hold of subscription '{subscription.id}'")
                return lifted

        # extended, lifted or switched off for good meanwhile: whoever wants it off wins
        if restored and current.status is SubscriptionStatus.DISABLED:
            await self._remnawave_sdk.users.disable_user(subscription.remnawave_user_id)
            await drop_connections(self._remnawave_sdk, subscription.remnawave_user_id)
        return current


def _liftable(
    subscription: SubscriptionDto,
    data: LiftSubscriptionHoldDto,
    hold_until: Optional[datetime],
    now: datetime,
) -> bool:
    # by timer: the same hold that was read, and run out
    if not subscription.is_held:
        return False
    return not data.by_timer or (
        hold_until is not None and subscription.hold_until == hold_until and hold_until <= now
    )

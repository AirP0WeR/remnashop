from contextlib import suppress
from datetime import timedelta
from typing import Final

from loguru import logger
from remnapy import RemnawaveSDK

from app.core.actor import Actor, actor_user_id
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.subscriptions.dto import PlaceSubscriptionHoldDto, SubscriptionDto
from app.modules.subscriptions.eligibility import (
    get_manageable_subscription,
    lock_live_subscription,
    subscription_owner,
)
from app.modules.subscriptions.events import (
    SubscriptionSwitchOffEvent,
    SwitchOffLiftedBy,
    SwitchOffSource,
)
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.panel import drop_connections
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.switch_offs import SwitchOffService
from app.modules.users import UserDto, UserRepository

_MAX_HOLD: Final[timedelta] = timedelta(days=365)


class PlaceSubscriptionHoldUseCase(UseCase[PlaceSubscriptionHoldDto, SubscriptionDto]):
    required_permission = Permission.SUBSCRIPTIONS_HOLD_PLACE

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        switch_offs: SwitchOffService,
        remnawave_sdk: RemnawaveSDK,
        lifecycle_service: SubscriptionLifecycleService,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._switch_offs = switch_offs
        self._remnawave_sdk = remnawave_sdk
        self._lifecycle_service = lifecycle_service
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, actor: Actor, data: PlaceSubscriptionHoldDto) -> SubscriptionDto:
        now = datetime_now()
        if data.until is not None and not now < data.until <= now + _MAX_HOLD:
            raise ValidationError(
                "Hold end must be in the future and within a year",
                code=ErrorCode.SUBSCRIPTION_HOLD_UNTIL_INVALID,
            )

        async with self._uow:
            await get_manageable_subscription(
                self._subscription_repository, self._user_repository, actor, data.subscription_id
            )
            subscription = await lock_live_subscription(
                self._subscription_repository, data.subscription_id
            )
            owner = await subscription_owner(self._user_repository, subscription)
            updated = await self._switch_offs.claim(
                subscription.id,
                SwitchOffSource.ADMIN,
                until=data.until,
                reason=data.reason,
                comment=data.comment,
                notify_customer=data.notify_customer,
                actor_id=actor_user_id(actor),
            )
            await self._publish(actor, owner, subscription, data)
            if subscription.status is SubscriptionStatus.DISABLED:
                # already off in the panel, for this hold or another reason
                logger.info(f"{actor.log} Placed hold on subscription '{subscription.id}'")
                return updated

        try:
            disabled = await self._remnawave_sdk.users.disable_user(subscription.remnawave_user_id)
        except Exception:
            if subscription.admin_hold is None:
                with suppress(Exception):
                    async with self._uow:
                        await self._switch_offs.abandon(subscription.id, SwitchOffSource.ADMIN)
                        # the panel never went off: nothing to tell the customer came back
                        await self._event_publisher.publish(
                            SubscriptionSwitchOffEvent(
                                actor=actor,
                                target=owner,
                                action="lift",
                                source=SwitchOffSource.ADMIN,
                                subscription_id=subscription.id,
                                until=data.until.isoformat() if data.until is not None else None,
                                reason=data.reason,
                                comment=data.comment,
                                notify_customer=data.notify_customer,
                                lifted_by=SwitchOffLiftedBy.SUPERSEDED,
                                restored=False,
                            )
                        )
            raise
        await drop_connections(self._remnawave_sdk, subscription.remnawave_user_id)

        async with self._uow:
            await lock_live_subscription(self._subscription_repository, subscription.id)
            updated = await self._lifecycle_service.sync_status(
                subscription.id, SubscriptionStatus(disabled.status)
            )

        logger.info(f"{actor.log} Placed hold on subscription '{subscription.id}'")
        return updated

    async def _publish(
        self,
        actor: Actor,
        owner: UserDto,
        subscription: SubscriptionDto,
        data: PlaceSubscriptionHoldDto,
    ) -> None:
        await self._event_publisher.publish(
            SubscriptionSwitchOffEvent(
                actor=actor,
                target=owner,
                action="update" if subscription.admin_hold is not None else "add",
                source=SwitchOffSource.ADMIN,
                subscription_id=subscription.id,
                until=data.until.isoformat() if data.until is not None else None,
                reason=data.reason,
                comment=data.comment,
                notify_customer=data.notify_customer,
            )
        )


class PlaceSilentHoldUseCase(PlaceSubscriptionHoldUseCase):
    # the disable route: switching a subscription off is a status change
    required_permission = Permission.SUBSCRIPTIONS_STATUS_MANAGE

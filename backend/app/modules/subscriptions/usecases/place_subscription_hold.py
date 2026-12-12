from contextlib import suppress
from datetime import datetime, timedelta
from typing import Final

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
from app.modules.subscriptions.dto import PlaceSubscriptionHoldDto, SubscriptionDto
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

_MAX_HOLD: Final[timedelta] = timedelta(days=365)
# a DISABLED row was switched off by someone else: lifting the hold couldn't tell whose
_HOLDABLE: Final[frozenset[SubscriptionStatus]] = frozenset(
    {SubscriptionStatus.ACTIVE, SubscriptionStatus.LIMITED, SubscriptionStatus.EXPIRED}
)


class PlaceSubscriptionHoldUseCase(UseCase[PlaceSubscriptionHoldDto, SubscriptionDto]):
    required_permission = Permission.SUBSCRIPTIONS_HOLD_PLACE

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
            if subscription.held_at is not None:
                # already off in the panel: only the terms change
                updated = await self._hold(actor, subscription, data, subscription.held_at)
                logger.info(f"{actor.log} Updated hold of subscription '{subscription.id}'")
                return updated
            if subscription.status not in _HOLDABLE:
                raise ValidationError(
                    f"Subscription '{subscription.id}' can't be held as {subscription.status}",
                    code=ErrorCode.SUBSCRIPTION_HOLD_NOT_ALLOWED,
                )
            grace = await self._settings_repository.get_grace_settings()

        users = self._remnawave_sdk.users
        panel_status = (await users.disable_user(subscription.remnawave_user_id)).status
        await drop_connections(self._remnawave_sdk, subscription.remnawave_user_id)

        try:
            async with self._uow:
                await lock_live_subscription(self._subscription_repository, subscription.id)
                await self._lifecycle_service.sync_status(
                    subscription.id, SubscriptionStatus(panel_status)
                )
                updated = await self._hold(actor, subscription, data, now)
        except Exception:
            with suppress(Exception):
                await self._undo_switch_off(subscription.id, subscription.remnawave_user_id, grace)
            raise

        logger.info(f"{actor.log} Placed hold on subscription '{subscription.id}'")
        return updated

    async def _undo_switch_off(
        self, subscription_id: int, remnawave_user_id: int, grace: GraceSettingsDto
    ) -> None:
        # a plan change keeps the panel user for its new row; only that row's state counts
        async with self._uow:
            owner = await self._subscription_repository.find_by_remnawave_user_id_for_update(
                remnawave_user_id
            )
        if (
            owner is None
            or owner.id != subscription_id
            or owner.status is SubscriptionStatus.DELETED
            or owner.is_held
        ):
            return
        await turn_on(self._remnawave_sdk, owner, grace)

    async def _hold(
        self,
        actor: Actor,
        subscription: SubscriptionDto,
        data: PlaceSubscriptionHoldDto,
        held_at: datetime,
    ) -> SubscriptionDto:
        updated = await self._subscription_repository.set_hold(
            subscription.id,
            held_at=held_at,
            until=data.until,
            reason=data.reason,
            comment=data.comment,
        )
        await self._event_publisher.publish(
            SubscriptionHoldEvent(
                actor=actor,
                target=await subscription_owner(self._user_repository, subscription),
                action="update" if subscription.held_at is not None else "place",
                subscription_id=subscription.id,
                until=data.until.isoformat() if data.until is not None else None,
                reason=data.reason,
                comment=data.comment,
            )
        )
        return updated

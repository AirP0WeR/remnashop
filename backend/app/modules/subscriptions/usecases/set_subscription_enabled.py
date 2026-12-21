from typing import Optional

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.subscriptions.dto import (
    HoldReason,
    PlaceSubscriptionHoldDto,
    SetSubscriptionEnabledDto,
    SubscriptionDto,
)
from app.modules.subscriptions.eligibility import (
    get_manageable_subscription,
    lock_live_subscription,
    subscription_owner,
)
from app.modules.subscriptions.events import (
    SubscriptionEditedEvent,
    SubscriptionSwitchOffEvent,
    SwitchOffLiftedBy,
    SwitchOffSource,
)
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.switch_offs import SwitchOffService
from app.modules.subscriptions.usecases.place_subscription_hold import PlaceSilentHoldUseCase
from app.modules.users import UserRepository


class SetSubscriptionEnabledUseCase(UseCase[SetSubscriptionEnabledDto, SubscriptionDto]):
    required_permission = Permission.SUBSCRIPTIONS_STATUS_MANAGE

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        switch_offs: SwitchOffService,
        place_silent_hold_use_case: PlaceSilentHoldUseCase,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._switch_offs = switch_offs
        self._place_silent_hold_use_case = place_silent_hold_use_case
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, actor: Actor, data: SetSubscriptionEnabledDto) -> SubscriptionDto:
        if not data.enabled:
            # switched off until an admin switches it on, without telling the customer
            return await self._place_silent_hold_use_case(
                actor,
                PlaceSubscriptionHoldDto(
                    subscription_id=data.subscription_id,
                    until=None,
                    reason=HoldReason.OTHER,
                    comment=None,
                    notify_customer=False,
                ),
            )

        async with self._uow:
            subscription = await get_manageable_subscription(
                self._subscription_repository, self._user_repository, actor, data.subscription_id
            )
            owner = await subscription_owner(self._user_repository, subscription)

        hold = subscription.admin_hold
        now = datetime_now()

        async def record(lifted: SubscriptionDto) -> None:
            if hold is not None:
                # the customer told of the pause hears it ended
                await self._event_publisher.publish(
                    SubscriptionSwitchOffEvent(
                        actor=actor,
                        target=owner,
                        action="lift",
                        source=SwitchOffSource.ADMIN,
                        subscription_id=subscription.id,
                        until=hold.until.isoformat() if hold.until else None,
                        reason=hold.reason,
                        comment=hold.comment,
                        notify_customer=hold.notify_customer,
                        return_days=hold.return_days,
                        extended_until=_extended_until(subscription, lifted),
                        lifted_by=SwitchOffLiftedBy.ADMIN,
                        restored=lifted.status is not SubscriptionStatus.DISABLED,
                        expired=lifted.expire_at <= now and lifted.grace_until is None,
                    )
                )
            if subscription.switch_off(SwitchOffSource.EXPIRY) is not None:
                # turned back on what the rule switched off: it leaves this expiry alone
                await self._subscription_repository.set_expiry_disable_handled_at(
                    subscription.id, now
                )
            await self._event_publisher.publish(
                SubscriptionEditedEvent(
                    actor=actor,
                    target=owner,
                    action="enable",
                    subscription_id=subscription.id,
                )
            )

        await self._switch_offs.release_all(
            subscription.id, SwitchOffLiftedBy.ADMIN, on_lifted=record
        )
        async with self._uow:
            updated = await lock_live_subscription(self._subscription_repository, subscription.id)

        logger.info(f"{actor.log} Set subscription '{subscription.id}' enabled")
        return updated


def _extended_until(before: SubscriptionDto, lifted: SubscriptionDto) -> Optional[str]:
    # only giving the pause's time back moves the expiry on while lifting it
    return lifted.expire_at.isoformat() if lifted.expire_at > before.expire_at else None

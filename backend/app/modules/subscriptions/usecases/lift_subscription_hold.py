from datetime import datetime
from typing import Optional

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.subscriptions.dto import LiftSubscriptionHoldDto, SubscriptionDto, SwitchOffDto
from app.modules.subscriptions.eligibility import get_manageable_subscription, subscription_owner
from app.modules.subscriptions.events import (
    SubscriptionSwitchOffEvent,
    SwitchOffLiftedBy,
    SwitchOffSource,
)
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.switch_offs import SwitchOffService
from app.modules.users import UserRepository


class LiftSubscriptionHoldUseCase(UseCase[LiftSubscriptionHoldDto, SubscriptionDto]):
    required_permission = Permission.SUBSCRIPTIONS_HOLD_LIFT

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        switch_offs: SwitchOffService,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._switch_offs = switch_offs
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
            hold = subscription.admin_hold
            if hold is None or not _liftable(hold, data, now):
                return subscription
            owner = await subscription_owner(self._user_repository, subscription)

        lifted_by = SwitchOffLiftedBy.TIMER if data.by_timer else SwitchOffLiftedBy.ADMIN
        published: list[bool] = []

        async def record(lifted: SubscriptionDto) -> None:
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
                    lifted_by=lifted_by,
                    restored=lifted.status is not SubscriptionStatus.DISABLED,
                    # in grace it connects again; the grace notice already asked to renew
                    expired=lifted.expire_at <= now and lifted.grace_until is None,
                )
            )
            published.append(True)

        # only the hold that was read: one changed or lifted meanwhile is left alone
        lifted = await self._switch_offs.release(
            subscription.id,
            SwitchOffSource.ADMIN,
            lifted_by,
            expected=hold,
            on_lifted=record,
        )
        if lifted.status is SubscriptionStatus.DELETED and not data.by_timer:
            # a plan change meanwhile carried the pause onto a new row, where it still holds
            raise ValidationError(
                f"Subscription '{subscription.id}' was deleted",
                code=ErrorCode.SUBSCRIPTION_DELETED,
            )
        if published:
            logger.info(f"{actor.log} Lifted hold of subscription '{subscription.id}'")
        return lifted


def _liftable(hold: SwitchOffDto, data: LiftSubscriptionHoldDto, now: datetime) -> bool:
    # by timer: only a hold that has run out
    return not data.by_timer or (hold.until is not None and hold.until <= now)


def _extended_until(before: SubscriptionDto, lifted: SubscriptionDto) -> Optional[str]:
    # only giving the pause's time back moves the expiry on while lifting it
    return lifted.expire_at.isoformat() if lifted.expire_at > before.expire_at else None

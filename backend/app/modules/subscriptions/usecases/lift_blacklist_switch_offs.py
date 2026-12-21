from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.ports import EventPublisher
from app.core.usecase import UseCase
from app.modules.subscriptions.dto import SubscriptionDto
from app.modules.subscriptions.events import (
    SubscriptionSwitchOffEvent,
    SwitchOffLiftedBy,
    SwitchOffSource,
)
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.switch_offs import SwitchOffService
from app.modules.users import UserDto, UserRepository


class LiftBlacklistSwitchOffsUseCase(UseCase[int, None]):
    """Takes the blacklist's switch-off off an unblocked customer's subscriptions."""

    # system-only: the unblock subscribers
    required_permission = None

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

    async def _execute(self, actor: Actor, data: int) -> None:
        async with self._uow:
            user = await self._user_repository.find_by_id(data)
            # blocked again since: the blacklist's reason stays
            if user is None or user.is_blocked:
                return
            subscriptions = await self._subscription_repository.get_live_by_user(data)

        failed: list[int] = []
        for subscription in subscriptions:
            if subscription.switch_off(SwitchOffSource.BLACKLIST) is None:
                continue
            try:
                await self._lift(actor, user, subscription.id)
            except Exception:
                logger.exception(
                    f"Failed to lift the blacklist off subscription '{subscription.id}'"
                )
                failed.append(subscription.id)
        # a retry skips what is already lifted
        if failed:
            raise RuntimeError(f"Lifting the blacklist failed for subscriptions {failed}")

    async def _lift(self, actor: Actor, user: UserDto, subscription_id: int) -> None:
        async def record(lifted: SubscriptionDto) -> None:
            await self._event_publisher.publish(
                SubscriptionSwitchOffEvent(
                    actor=actor,
                    target=user,
                    action="lift",
                    source=SwitchOffSource.BLACKLIST,
                    subscription_id=subscription_id,
                    lifted_by=SwitchOffLiftedBy.UNBLOCK,
                    restored=lifted.status is not SubscriptionStatus.DISABLED,
                )
            )

        await self._switch_offs.release(
            subscription_id, SwitchOffSource.BLACKLIST, SwitchOffLiftedBy.UNBLOCK, on_lifted=record
        )
        logger.info(f"{actor.log} Lifted the blacklist off subscription '{subscription_id}'")

import time
from typing import Final

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.subscriptions.dto import LiftSubscriptionHoldDto
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.usecases.lift_subscription_hold import LiftSubscriptionHoldUseCase

_BATCH: Final[int] = 100
# short of the cron's lock, so the next run never lifts the same holds alongside
_TIME_BUDGET_S: Final[float] = 45.0


class SweepSubscriptionHoldsUseCase(UseCase[None, None]):
    # system-only: the minute cron
    required_permission = None

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        uow: UnitOfWork,
        lift_subscription_hold_use_case: LiftSubscriptionHoldUseCase,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._uow = uow
        self._lift_subscription_hold_use_case = lift_subscription_hold_use_case

    async def _execute(self, actor: Actor, data: None) -> None:
        deadline = time.monotonic() + _TIME_BUDGET_S
        # tried this run: a hold that keeps failing must not stop the ones behind it
        tried: list[int] = []
        while time.monotonic() < deadline:
            async with self._uow:
                due = await self._subscription_repository.list_due_admin_holds(
                    datetime_now(), _BATCH, exclude_ids=tried
                )
            if not due:
                return
            for subscription in due:
                if time.monotonic() > deadline:
                    return
                tried.append(subscription.id)
                try:
                    await self._lift_subscription_hold_use_case.system(
                        LiftSubscriptionHoldDto(subscription_id=subscription.id, by_timer=True)
                    )
                except Exception:
                    logger.exception(f"Failed to lift hold of subscription '{subscription.id}'")

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import BlacklistSubscriptionAction, SubscriptionStatus
from app.core.usecase import UseCase
from app.modules.blacklist import BlacklistRepository
from app.modules.subscriptions.dto import (
    ApplyBlacklistSubscriptionActionDto,
    SetSubscriptionEnabledDto,
)
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.usecases.delete_user_subscriptions import (
    DeleteUserSubscriptionsUseCase,
)
from app.modules.subscriptions.usecases.set_subscription_enabled import (
    SetSubscriptionEnabledUseCase,
)
from app.modules.users import UserRepository


class ApplyBlacklistSubscriptionActionUseCase(UseCase[ApplyBlacklistSubscriptionActionDto, None]):
    """Disables or deletes the live subscriptions of customers the blacklist just blocked."""

    required_permission = None

    def __init__(
        self,
        blacklist_repository: BlacklistRepository,
        user_repository: UserRepository,
        subscription_repository: SubscriptionRepository,
        set_subscription_enabled_use_case: SetSubscriptionEnabledUseCase,
        delete_user_subscriptions_use_case: DeleteUserSubscriptionsUseCase,
        uow: UnitOfWork,
    ) -> None:
        self._blacklist_repository = blacklist_repository
        self._user_repository = user_repository
        self._subscription_repository = subscription_repository
        self._set_subscription_enabled_use_case = set_subscription_enabled_use_case
        self._delete_user_subscriptions_use_case = delete_user_subscriptions_use_case
        self._uow = uow

    async def _execute(self, actor: Actor, data: ApplyBlacklistSubscriptionActionDto) -> None:
        async with self._uow:
            action = (await self._blacklist_repository.get_settings()).subscription_action
        if action is BlacklistSubscriptionAction.NONE:
            return

        failed: list[int] = []
        for user_id in data.user_ids:
            try:
                await self._apply(user_id, action)
            except Exception:
                logger.exception(f"Blacklist subscription {action} failed for user '{user_id}'")
                failed.append(user_id)
        # a retry skips what is already disabled or deleted
        if failed:
            raise RuntimeError(f"Blacklist subscription {action} failed for users {failed}")

    async def _apply(self, user_id: int, action: BlacklistSubscriptionAction) -> None:
        async with self._uow:
            user = await self._user_repository.find_by_id(user_id)
            # unblocked since the reconcile: leave their access alone
            if user is None or not user.is_blocked:
                return
            subscriptions = await self._subscription_repository.get_live_by_user(user_id)
        if not subscriptions:
            return

        if action is BlacklistSubscriptionAction.DELETE:
            await self._delete_user_subscriptions_use_case.system(user_id)
            return
        for subscription in subscriptions:
            if subscription.status is not SubscriptionStatus.DISABLED or subscription.is_held:
                await self._set_subscription_enabled_use_case.system(
                    SetSubscriptionEnabledDto(subscription_id=subscription.id, enabled=False)
                )

from contextlib import suppress
from typing import Final

from loguru import logger
from remnapy import RemnawaveSDK
from remnapy.exceptions import NotFoundError as RemnawaveNotFoundError
from remnapy.models import BulkDeleteUsersRequestDto

from app.modules.subscriptions.dto import SubscriptionDto
from app.modules.subscriptions.repository import SubscriptionRepository

# the panel's cap on one bulk request
_PANEL_BULK_MAX: Final[int] = 500


class PanelSubscriptionRevoker:
    """Also the SubscriptionRevoker port for users, which sits below this module."""

    def __init__(
        self, subscription_repository: SubscriptionRepository, remnawave_sdk: RemnawaveSDK
    ) -> None:
        self._subscription_repository = subscription_repository
        self._remnawave_sdk = remnawave_sdk

    async def revoke(self, subscription: SubscriptionDto) -> None:
        # Panel first: a failed call propagates before anything local claims
        # access is gone. The row stays as history, marked DELETED so reconcile
        # leaves it alone.
        with suppress(RemnawaveNotFoundError):  # already removed in the panel itself
            await self._remnawave_sdk.users.delete_user(subscription.remnawave_user_id)
        await self._subscription_repository.mark_deleted(subscription.id)
        logger.info(
            f"Revoked panel user '{subscription.remnawave_user_id}' "
            f"of user '{subscription.user_id}'"
        )

    async def revoke_all_by_user(self, user_id: int) -> None:
        for subscription in await self._subscription_repository.get_live_by_user(user_id):
            await self.revoke(subscription)

    async def revoke_many(self, subscriptions: list[SubscriptionDto]) -> None:
        # panel first, as in revoke; the panel skips users it no longer has
        for start in range(0, len(subscriptions), _PANEL_BULK_MAX):
            chunk = subscriptions[start : start + _PANEL_BULK_MAX]
            await self._remnawave_sdk.users_bulk_actions.bulk_delete_users(
                BulkDeleteUsersRequestDto(
                    user_ids=[subscription.remnawave_user_id for subscription in chunk]
                )
            )
        for subscription in subscriptions:
            await self._subscription_repository.mark_deleted(subscription.id)
        logger.info(f"Revoked {len(subscriptions)} panel users in bulk")

    async def revoke_all_by_users(self, user_ids: list[int]) -> None:
        subscriptions = [
            subscription
            for user_id in user_ids
            for subscription in await self._subscription_repository.get_live_by_user(user_id)
        ]
        await self.revoke_many(subscriptions)

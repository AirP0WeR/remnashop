from typing import Optional

from loguru import logger
from remnapy import RemnawaveSDK

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.ports import EventPublisher
from app.core.usecase import UseCase
from app.modules.settings import SettingsRepository
from app.modules.subscriptions.dto import (
    ChannelMembershipAction,
    ChannelMembershipDto,
    ChannelMembershipResultDto,
    SubscriptionDto,
)
from app.modules.subscriptions.events import (
    SubscriptionEditAction,
    SubscriptionEditedEvent,
    SwitchOffLiftedBy,
    SwitchOffSource,
)
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.panel import drop_connections
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.switch_offs import SwitchOffService
from app.modules.subscriptions.trial_revocation import TrialRevocationService
from app.modules.users import UserDto, UserRepository


def _affected(subscription: SubscriptionDto, joined: bool) -> bool:
    if not subscription.is_trial:
        return False
    if joined:
        # only what a channel leave paused comes back, and only once nothing else holds it
        return subscription.switch_off(SwitchOffSource.CHANNEL) is not None
    return subscription.status is SubscriptionStatus.ACTIVE


class ApplyChannelMembershipUseCase(
    UseCase[ChannelMembershipDto, Optional[ChannelMembershipResultDto]]
):
    """Pauses a customer's trials when they leave the required channel and
    resumes them on return, or revokes them for good when the shop says so.
    Returns the customer and what happened when anything changed."""

    required_permission = None

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        settings_repository: SettingsRepository,
        remnawave_sdk: RemnawaveSDK,
        lifecycle_service: SubscriptionLifecycleService,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
        trial_revocation: TrialRevocationService,
        switch_offs: SwitchOffService,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._settings_repository = settings_repository
        self._remnawave_sdk = remnawave_sdk
        self._lifecycle_service = lifecycle_service
        self._event_publisher = event_publisher
        self._uow = uow
        self._trial_revocation = trial_revocation
        self._switch_offs = switch_offs

    async def _execute(
        self, actor: Actor, data: ChannelMembershipDto
    ) -> Optional[ChannelMembershipResultDto]:
        async with self._uow:
            requirements = await self._settings_repository.get_bot_requirements()
            if not (
                requirements.trial_channel_guard
                and requirements.channel_required
                and requirements.channel_id == data.chat_id
            ):
                return None
            user = await self._user_repository.find_by_telegram_id(data.telegram_id)
            if user is None:
                return None
            revoke = requirements.revoke_trial_on_channel_leave and not data.joined
            owned = (
                [] if revoke else await self._subscription_repository.get_active_by_user(user.id)
            )

        if revoke:
            if await self._trial_revocation.revoke(actor, user):
                return ChannelMembershipResultDto(user=user, action=ChannelMembershipAction.REVOKED)
            return None

        targets = [s for s in owned if _affected(s, data.joined)]
        changed = 0
        for listed in targets:
            if data.joined:
                changed += await self._resume(actor, user, listed.id)
                continue
            async with self._uow:
                subscription = await self._subscription_repository.get_by_id_for_update(listed.id)
                if subscription.user_id != user.id or not _affected(subscription, data.joined):
                    continue
                # A revocation or paid upgrade must not race the panel toggle; the reason
                # goes in first, so the panel's echo finds it
                await self._switch_offs.claim(subscription.id, SwitchOffSource.CHANNEL)
                panel_status = (
                    await self._remnawave_sdk.users.disable_user(subscription.remnawave_user_id)
                ).status
                await drop_connections(self._remnawave_sdk, subscription.remnawave_user_id)
                await self._lifecycle_service.sync_status(
                    subscription.id, SubscriptionStatus(panel_status)
                )
                await self._publish(actor, user, subscription.id, "disable")
                changed += 1

        if not changed:
            return None
        verb = "Resumed" if data.joined else "Paused"
        logger.info(f"{actor.log} {verb} {changed} trial(s) of {user.log} on channel membership")
        action = ChannelMembershipAction.RESUMED if data.joined else ChannelMembershipAction.PAUSED
        return ChannelMembershipResultDto(user=user, action=action)

    async def _resume(self, actor: Actor, user: UserDto, subscription_id: int) -> bool:
        resumed: list[bool] = []

        async def record(lifted: SubscriptionDto) -> None:
            # another reason or a block keeps it off: nothing came back
            if lifted.status is SubscriptionStatus.DISABLED:
                return
            await self._publish(actor, user, subscription_id, "enable")
            resumed.append(True)

        await self._switch_offs.release(
            subscription_id,
            SwitchOffSource.CHANNEL,
            SwitchOffLiftedBy.CHANNEL,
            keep_panel_off=user.is_blocked,
            on_lifted=record,
        )
        return bool(resumed)

    async def _publish(
        self, actor: Actor, user: UserDto, subscription_id: int, action: SubscriptionEditAction
    ) -> None:
        await self._event_publisher.publish(
            SubscriptionEditedEvent(
                actor=actor, target=user, action=action, subscription_id=subscription_id
            )
        )

from typing import Final, cast

from app.core.event_bus import EventBus
from app.core.events import StoredEvent
from app.modules.blacklist import BlacklistReconciledEvent
from app.modules.subscriptions.dispatch import (
    ApplyBlacklistSubscriptionActionDispatch,
    LiftBlacklistSwitchOffsDispatch,
)
from app.modules.subscriptions.tasks import (
    apply_blacklist_subscription_action_task,
    lift_blacklist_switch_offs_task,
)
from app.modules.users import UserBlockChangedEvent, UsersBulkUnblockedEvent

_apply_blacklist_action: Final[ApplyBlacklistSubscriptionActionDispatch] = cast(
    ApplyBlacklistSubscriptionActionDispatch, apply_blacklist_subscription_action_task
)
_lift_blacklist: Final[LiftBlacklistSwitchOffsDispatch] = cast(
    LiftBlacklistSwitchOffsDispatch, lift_blacklist_switch_offs_task
)


async def _on_blacklist_reconciled(event: BlacklistReconciledEvent, entry: StoredEvent) -> None:
    await _apply_blacklist_action.kiq(user_ids=event.blocked_user_ids)


async def _on_block_changed(event: UserBlockChangedEvent, entry: StoredEvent) -> None:
    if event.action == "unblock":
        await _lift_blacklist.kiq(user_id=event.target.id)


async def _on_bulk_unblocked(event: UsersBulkUnblockedEvent, entry: StoredEvent) -> None:
    for user_id in event.user_ids:
        await _lift_blacklist.kiq(user_id=user_id)


def register_subscribers(bus: EventBus) -> None:
    bus.subscribe(BlacklistReconciledEvent, _on_blacklist_reconciled)
    bus.subscribe(UserBlockChangedEvent, _on_block_changed)
    bus.subscribe(UsersBulkUnblockedEvent, _on_bulk_unblocked)

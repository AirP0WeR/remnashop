from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Optional, TypeAlias

from loguru import logger
from remnapy import RemnawaveSDK

from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.utils.time import datetime_now
from app.modules.settings import SettingsRepository
from app.modules.subscriptions.dto import HoldReason, SubscriptionDto, SwitchOffDto
from app.modules.subscriptions.events import SwitchOffLiftedBy, SwitchOffSource
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.panel import drop_connections, turn_on
from app.modules.subscriptions.paused_time import expiry_with_paused_time
from app.modules.subscriptions.repository import SubscriptionRepository

# runs in the transaction that lifts, with the row as lifted: the caller's event goes there
OnLifted: TypeAlias = Callable[[SubscriptionDto], Awaitable[None]]


async def carry_switch_offs(
    repository: SubscriptionRepository, old: SubscriptionDto, new: SubscriptionDto
) -> SubscriptionDto:
    """The reasons of a row replaced by `new` (mark_deleted lifted them from it). A row
    switched on has none, as sync_status ends them all leaving DISABLED."""
    if new.status is not SubscriptionStatus.DISABLED:
        return new
    for off in old.switch_offs:
        if off.source is SwitchOffSource.EXPIRY and new.expire_at > datetime_now():
            # the paid term ends it, as a renewal does
            continue
        if off.source is SwitchOffSource.CHANNEL and not new.is_trial:
            # the channel guards trials only: a rejoin would never lift it from a paid row
            continue
        new = await repository.add_switch_off(
            new.id,
            off.source,
            now=off.created_at,
            until=off.until,
            reason=off.reason,
            comment=off.comment,
            notify_customer=off.notify_customer,
            return_days=off.return_days,
            actor_id=off.actor_id,
        )
    return new


def paused_meanwhile(before: SubscriptionDto, locked: SubscriptionDto) -> bool:
    """A reason other than the expiry put while a purchase's panel call turned it on: that
    pause saw the row off and left the panel alone."""
    return any(
        off.source is not SwitchOffSource.EXPIRY and off not in before.switch_offs
        for off in locked.switch_offs
    )


async def switch_back_off(
    remnawave_sdk: RemnawaveSDK,
    repository: SubscriptionRepository,
    uow: UnitOfWork,
    subscription: SubscriptionDto,
) -> None:
    """The row is DISABLED with its reasons either way; a failure is left to the restore
    cron, before the panel's next webhook reads the switched-on user as lifting them."""
    try:
        await remnawave_sdk.users.disable_user(subscription.remnawave_user_id)
    except Exception:
        logger.exception(f"Failed to switch subscription '{subscription.id}' back off")
        async with uow:
            await repository.mark_panel_restore_due(subscription.id, datetime_now())
        return
    await drop_connections(remnawave_sdk, subscription.remnawave_user_id)


def _with_paused_time(
    current: SubscriptionDto,
    hold: Optional[SwitchOffDto],
    seen: list[SwitchOffDto],
    now: datetime,
) -> tuple[Optional[datetime], list[SwitchOffDto]]:
    """The expiry lifting `hold` gives back, and the reasons to lift with it: a term given
    back ends the expiry rule's switch-off, as a renewal does."""
    extended = expiry_with_paused_time(current, hold, now)
    expiry = current.switch_off(SwitchOffSource.EXPIRY)
    if extended is not None and expiry is not None and expiry not in seen:
        return extended, [*seen, expiry]
    return extended, seen


def _unchanged(
    locked: SubscriptionDto,
    seen: list[SwitchOffDto],
    asked: list[SwitchOffDto],
    hold: Optional[SwitchOffDto],
) -> list[SwitchOffDto]:
    # a reason put again meanwhile (new terms, new claim) is a new one: it stays
    unchanged = [off for off in locked.switch_offs if off in seen]
    if hold in unchanged:
        return unchanged
    # the expiry's reason goes only with the time given back
    return [off for off in unchanged if off in asked]


class SwitchOffService:
    """Puts and lifts the reasons a subscription is switched off; the panel comes back on
    only once the last one is gone."""

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        settings_repository: SettingsRepository,
        lifecycle_service: SubscriptionLifecycleService,
        remnawave_sdk: RemnawaveSDK,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._settings_repository = settings_repository
        self._lifecycle_service = lifecycle_service
        self._remnawave_sdk = remnawave_sdk
        self._uow = uow

    async def claim(
        self,
        subscription_id: int,
        source: SwitchOffSource,
        *,
        until: Optional[datetime] = None,
        reason: Optional[HoldReason] = None,
        comment: Optional[str] = None,
        notify_customer: bool = True,
        return_days: bool = False,
        actor_id: Optional[int] = None,
    ) -> SubscriptionDto:
        """Committed before the caller switches the panel off, so the panel's echo finds
        the reason and doesn't read the switch-off as its own. Inside a caller's open
        transaction (the channel pause) it commits with that one: the row lock keeps the
        echo waiting until then."""
        async with self._uow:
            await self._subscription_repository.get_by_id_for_update(subscription_id)
            return await self._subscription_repository.add_switch_off(
                subscription_id,
                source,
                now=datetime_now(),
                until=until,
                reason=reason,
                comment=comment,
                notify_customer=notify_customer,
                return_days=return_days,
                actor_id=actor_id,
            )

    async def abandon(self, subscription_id: int, source: SwitchOffSource) -> SubscriptionDto:
        """The panel refused the switch-off the claim was for."""
        async with self._uow:
            await self._subscription_repository.get_by_id_for_update(subscription_id)
            return await self._subscription_repository.lift_switch_off(
                subscription_id,
                source,
                lifted_by=SwitchOffLiftedBy.SUPERSEDED,
                now=datetime_now(),
            )

    async def release(
        self,
        subscription_id: int,
        source: SwitchOffSource,
        lifted_by: SwitchOffLiftedBy,
        *,
        expected: Optional[SwitchOffDto] = None,
        on_lifted: Optional[OnLifted] = None,
    ) -> SubscriptionDto:
        """`expected`: lift only that reason, still unchanged under the lock."""
        return await self._release(subscription_id, {source}, lifted_by, expected, on_lifted)

    async def release_all(
        self,
        subscription_id: int,
        lifted_by: SwitchOffLiftedBy,
        *,
        on_lifted: Optional[OnLifted] = None,
    ) -> SubscriptionDto:
        """Also turns on a DISABLED row left without a reason."""
        return await self._release(subscription_id, None, lifted_by, None, on_lifted)

    async def _release(
        self,
        subscription_id: int,
        sources: Optional[set[SwitchOffSource]],
        lifted_by: SwitchOffLiftedBy,
        expected: Optional[SwitchOffDto],
        on_lifted: Optional[OnLifted],
    ) -> SubscriptionDto:
        async with self._uow:
            current = await self._subscription_repository.get_by_id_for_update(subscription_id)
            seen = [
                off
                for off in current.switch_offs
                if (sources is None or off.source in sources)
                and (expected is None or off == expected)
            ]
            now = datetime_now()
            hold = next((off for off in seen if off.source is SwitchOffSource.ADMIN), None)
            asked = seen
            extended, seen = _with_paused_time(current, hold, seen, now)
            bare = sources is None and current.status is SubscriptionStatus.DISABLED
            if not seen and not bare:
                return current
            if (
                len(seen) < len(current.switch_offs)
                or current.status is not SubscriptionStatus.DISABLED
            ):
                # nothing to turn on: another reason keeps it off, or it never was
                lifted = await self._settle_paused_time(
                    await self._lift(subscription_id, seen, lifted_by),
                    extended,
                    now,
                    given_back=True,
                    panel_has_it=False,
                )
                if on_lifted is not None:
                    await on_lifted(lifted)
                return lifted
            grace = await self._settings_repository.get_grace_settings()

        # a refusal here leaves every reason in place
        panel_status = await turn_on(self._remnawave_sdk, current, grace, expire_at=extended)

        settled = await self._settle_lift(
            subscription_id,
            current,
            seen,
            asked,
            hold,
            extended,
            now,
            panel_status,
            lifted_by,
            on_lifted,
        )
        if settled.status is SubscriptionStatus.DELETED:
            # out of the old row's lock: the successor is locked first, as the restore
            # cron and a change's rollback do
            async with self._uow:
                await self._switch_successor_back_off(current)
        return settled

    async def _settle_lift(
        self,
        subscription_id: int,
        current: SubscriptionDto,
        seen: list[SwitchOffDto],
        asked: list[SwitchOffDto],
        hold: Optional[SwitchOffDto],
        extended: Optional[datetime],
        now: datetime,
        panel_status: SubscriptionStatus,
        lifted_by: SwitchOffLiftedBy,
        on_lifted: Optional[OnLifted],
    ) -> SubscriptionDto:
        async with self._uow:
            locked = await self._subscription_repository.get_by_id_for_update(subscription_id)
            if locked.status is SubscriptionStatus.DELETED:
                # a plan change meanwhile handed the panel user to a new row
                return locked
            unchanged = _unchanged(locked, seen, asked, hold)
            if seen and not unchanged:
                if not locked.is_switched_off:
                    return await self._lifted_meanwhile(
                        subscription_id, seen, panel_status, lifted_by, on_lifted
                    )
                # every reason it came for was put again: nothing lifted
                lifted = await self._settle_paused_time(
                    locked, extended, now, given_back=False, panel_has_it=True
                )
            else:
                lifted = await self._settle_paused_time(
                    (
                        await self._lift(subscription_id, unchanged, lifted_by)
                        if unchanged
                        else locked
                    ),
                    extended,
                    now,
                    given_back=hold in unchanged,
                    panel_has_it=True,
                )
                if not lifted.is_switched_off:
                    lifted = await self._lifecycle_service.sync_status(
                        subscription_id, panel_status, lifted_by=lifted_by
                    )
                if on_lifted is not None:
                    await on_lifted(lifted)
                if not lifted.is_switched_off:
                    return lifted

        # a reason put meanwhile wants it off
        await switch_back_off(self._remnawave_sdk, self._subscription_repository, self._uow, lifted)
        return lifted

    async def _settle_paused_time(
        self,
        lifted: SubscriptionDto,
        extended: Optional[datetime],
        now: datetime,
        *,
        given_back: bool,
        panel_has_it: bool,
    ) -> SubscriptionDto:
        """The row takes the pause's time once its lift went through; where the panel's
        expiry differs from the row's, the minute cron pushes the row's."""
        if extended is None:
            return lifted
        if given_back is not panel_has_it:
            await self._subscription_repository.mark_panel_restore_due(lifted.id, now)
        if given_back:
            return await self._lifecycle_service.give_back_paused_time(lifted.id, extended)
        return lifted

    async def _switch_successor_back_off(self, current: SubscriptionDto) -> None:
        # a plan change meanwhile handed the panel user to a new row, which may carry the
        # reasons on
        successor = await self._subscription_repository.find_by_remnawave_user_id_for_update(
            current.remnawave_user_id
        )
        if successor is None or not successor.is_switched_off:
            return
        # under the new row's lock: its switch-on webhook waits and finds the reasons
        await switch_back_off(
            self._remnawave_sdk, self._subscription_repository, self._uow, successor
        )

    async def _lifted_meanwhile(
        self,
        subscription_id: int,
        seen: list[SwitchOffDto],
        panel_status: SubscriptionStatus,
        lifted_by: SwitchOffLiftedBy,
        on_lifted: Optional[OnLifted],
    ) -> SubscriptionDto:
        # the panel is on, as it should be
        synced = await self._lifecycle_service.sync_status(
            subscription_id, panel_status, lifted_by=lifted_by
        )
        # by the webhook of our own switch-on, which records no lift of its own
        echoed = await self._subscription_repository.claim_panel_lifts(
            [off.id for off in seen], lifted_by=lifted_by
        )
        if echoed and on_lifted is not None:
            await on_lifted(synced)
        return synced

    async def _lift(
        self, subscription_id: int, offs: list[SwitchOffDto], lifted_by: SwitchOffLiftedBy
    ) -> SubscriptionDto:
        now = datetime_now()
        for off in offs:
            lifted = await self._subscription_repository.lift_switch_off(
                subscription_id, off.source, lifted_by=lifted_by, now=now
            )
        return lifted

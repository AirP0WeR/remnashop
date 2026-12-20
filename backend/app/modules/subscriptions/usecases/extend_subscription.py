from datetime import datetime, timedelta
from typing import Optional

from loguru import logger
from remnapy import RemnawaveSDK
from remnapy.enums import UserStatus

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    AppError,
    ConflictError,
    RemnawavePanelUnavailableError,
    ValidationError,
)
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now, truncate_to_ms
from app.modules.settings import GraceSettingsDto, SettingsRepository
from app.modules.subscriptions.dto import (
    ExtendSubscriptionDto,
    SubscriptionDto,
    UpdateSubscriptionDto,
)
from app.modules.subscriptions.eligibility import (
    get_manageable_subscription,
    lock_live_subscription,
    subscription_owner,
)
from app.modules.subscriptions.events import SubscriptionEditedEvent
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.panel import (
    panel_update,
    restore,
    restore_expiry_switch_off,
    revert_panel_to_owner,
)
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users import UserRepository


class ExtendUnansweredError(RemnawavePanelUnavailableError):
    """The panel may have taken the new expiry: a retry passes `counted_from` back, so
    the days aren't added to an expiry that already has them."""

    def __init__(self, counted_from: datetime) -> None:
        super().__init__("The panel gave no answer to an extended expiry")
        self.counted_from = counted_from


def _counted_from(locked: SubscriptionDto, data: ExtendSubscriptionDto) -> datetime:
    if data.counted_from is None:
        return locked.expire_at
    extended = data.counted_from + timedelta(days=data.days)
    if truncate_to_ms(locked.expire_at) not in (
        truncate_to_ms(data.counted_from),
        # the panel took the days and a sync brought them into the row
        truncate_to_ms(extended),
    ):
        raise _outcome_unknown()
    return data.counted_from


def _outcome_unknown() -> AppError:
    # not a skip: whether the days are in the new expiry is unknown
    return AppError(
        "The expiry changed while the panel gave no answer",
        code=ErrorCode.REMNAWAVE_UNAVAILABLE,
    )


class ExtendSubscriptionUseCase(UseCase[ExtendSubscriptionDto, SubscriptionDto]):
    """Call outside an open unit of work: a caller's rollback can't undo the panel push."""

    required_permission = Permission.SUBSCRIPTIONS_UPDATE

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        remnawave_sdk: RemnawaveSDK,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
        lifecycle_service: SubscriptionLifecycleService,
        settings_repository: SettingsRepository,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._remnawave_sdk = remnawave_sdk
        self._event_publisher = event_publisher
        self._uow = uow
        self._lifecycle_service = lifecycle_service
        self._settings_repository = settings_repository

    async def _execute(self, actor: Actor, data: ExtendSubscriptionDto) -> SubscriptionDto:
        locked: Optional[SubscriptionDto] = None
        grace: Optional[GraceSettingsDto] = None
        pushed = False
        try:
            async with self._uow:
                await get_manageable_subscription(
                    self._subscription_repository,
                    self._user_repository,
                    actor,
                    data.subscription_id,
                )
                # counted from the locked row: a renewal that landed first stays
                locked = await lock_live_subscription(
                    self._subscription_repository, data.subscription_id
                )
                if locked.is_unlimited:
                    raise ValidationError(
                        "An unlimited subscription can't be extended",
                        code=ErrorCode.SUBSCRIPTION_UNLIMITED,
                    )
                counted_from = _counted_from(locked, data)
                expire_at = counted_from + timedelta(days=data.days)
                # the panel refuses a past expireAt on update
                if expire_at <= datetime_now():
                    raise ValidationError(
                        "The extended expiry is still in the past",
                        code=ErrorCode.SUBSCRIPTION_EXPIRE_AT_IN_PAST,
                    )
                await self._check_no_renewal_in_flight(locked, data)
                if locked.grace_until is not None:
                    grace = await self._settings_repository.get_grace_settings()

                subscription = await self._subscription_repository.update(
                    UpdateSubscriptionDto(subscription_id=locked.id, expire_at=expire_at)
                )
                if grace is not None:
                    subscription = await self._subscription_repository.set_grace_until(
                        subscription.id, None
                    )
                # a hand-set end: the next calendar term counts from its day
                subscription = await self._subscription_repository.set_term_anchor_day(
                    subscription.id, None
                )

                # absolute, so a retry after a rolled-back bulk extend lands on the same
                # date
                request = (
                    restore(subscription, left_grace=grace)
                    if grace is not None
                    else panel_update(id=subscription.remnawave_user_id, expire_at=expire_at)
                )
                # the rule's mark, not the status: it is set before the rule's panel call,
                # while the row is still EXPIRED
                if locked.expiry_disabled_at is not None or (
                    # the panel user may still be off: the push that turns it on failed
                    locked.panel_restore_due_at is not None
                    and locked.status is SubscriptionStatus.ACTIVE
                ):
                    request = request.model_copy(update={"status": UserStatus.ACTIVE})
                try:
                    panel_user = await self._remnawave_sdk.users.update_user(request)
                except RemnawavePanelUnavailableError as error:
                    raise ExtendUnansweredError(counted_from) from error
                pushed = True
                subscription = await self._lifecycle_service.sync_status(
                    subscription.id, SubscriptionStatus(panel_user.status)
                )
                await self._event_publisher.publish(
                    SubscriptionEditedEvent(
                        actor=actor,
                        target=await subscription_owner(self._user_repository, subscription),
                        action="extend",
                        subscription_id=subscription.id,
                        changed_fields=["expire_at"],
                    )
                )
        except Exception:
            if pushed and locked is not None:
                await revert_panel_to_owner(
                    self._remnawave_sdk, self._subscription_repository, self._uow, locked, grace
                )
                if locked.expiry_disabled_at is not None:
                    await restore_expiry_switch_off(
                        self._remnawave_sdk,
                        self._subscription_repository,
                        self._lifecycle_service,
                        self._uow,
                        locked,
                    )
            raise

        logger.info(f"{actor.log} Extended subscription '{subscription.id}' by {data.days} days")
        return subscription

    async def _check_no_renewal_in_flight(
        self, locked: SubscriptionDto, data: ExtendSubscriptionDto
    ) -> None:
        """A renewal writes its expiry to the panel before it locks the row: a panel ahead
        of the locked row is a paid term an absolute date would overwrite. Known gap: a
        renewal that writes between this read and the push."""
        if locked.panel_restore_due_at is not None:
            # the panel waits for the row's own configuration
            return
        panel_user = await self._remnawave_sdk.users.get_user_by_id(locked.remnawave_user_id)
        panel_expire_at = truncate_to_ms(panel_user.expire_at)
        ahead_by_design = [locked.grace_until, locked.grace_ended_at]
        if data.counted_from is not None:
            ahead_by_design.append(data.counted_from + timedelta(days=data.days))
        if panel_expire_at <= truncate_to_ms(locked.expire_at) or panel_expire_at in (
            truncate_to_ms(value) for value in ahead_by_design if value is not None
        ):
            return
        if data.counted_from is not None:
            raise _outcome_unknown()
        raise ConflictError(
            "The panel holds a later expiry than the subscription",
            code=ErrorCode.PURCHASE_IN_PROGRESS,
        )

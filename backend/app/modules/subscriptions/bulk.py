from datetime import datetime, timedelta
from typing import Final, cast

from loguru import logger
from redis.asyncio import Redis
from remnapy import RemnawaveSDK
from remnapy.models import BulkExtendExpirationDateRequestDto

from app.core.actor import Actor
from app.core.bulk_jobs import (
    BULK_DONE,
    BulkJobDto,
    BulkOutcome,
    BulkOutcomeResult,
    classify_bulk_error,
    read_bulk_job_actor,
)
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError, RemnawavePanelUnavailableError
from app.core.ports import EventPublisher
from app.core.utils.time import datetime_now
from app.modules.subscriptions.dto import SubscriptionDto, UpdateSubscriptionDto
from app.modules.subscriptions.eligibility import (
    get_manageable_subscription,
    lock_live_subscription,
    subscription_owner,
)
from app.modules.subscriptions.events import (
    SubscriptionBulkAction,
    SubscriptionBulkJobEvent,
    SubscriptionEditedEvent,
)
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.revoker import PanelSubscriptionRevoker
from app.modules.users import UserRepository

SUBSCRIPTION_BULK_SCOPE: Final[str] = "subscriptions"


async def publish_bulk_finished(
    job: BulkJobDto, *, redis: Redis, event_publisher: EventPublisher, uow: UnitOfWork
) -> None:
    job_id = cast(str, job.job_id)
    actor = await read_bulk_job_actor(redis, job_id)
    async with uow:
        await event_publisher.publish(
            SubscriptionBulkJobEvent(
                actor=actor,
                phase="finished",
                bulk_action=SubscriptionBulkAction(job.action),
                job_id=job_id,
                status=job.status,
                total=job.total,
                done=job.done,
                skipped=job.skipped,
                failed=job.failed,
            )
        )


class _PanelExtendOutcomeUnknownError(Exception):
    """The bulk extend got no answer: the panel may have added the days already."""


def _skipped(code: ErrorCode) -> BulkOutcomeResult:
    return BulkOutcomeResult(outcome=BulkOutcome.SKIPPED, code=code)


def _needs_own_push(subscription: SubscriptionDto) -> bool:
    """The panel doesn't hold the row's expiry, so days can't be added to it, or the
    expiry rule switched the panel user off, or is about to, and more days switch it on."""
    return (
        subscription.grace_until is not None
        # the panel refuses a past expiry, so after grace it keeps the grace end
        or (
            subscription.grace_ended_at is not None
            and subscription.grace_ended_at > subscription.expire_at
        )
        or subscription.panel_restore_due_at is not None
        or subscription.expiry_disabled_at is not None
    )


async def _lock_manageable(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    actor: Actor,
    ids: list[int],
    results: dict[int, BulkOutcomeResult],
) -> list[SubscriptionDto]:
    locked: list[SubscriptionDto] = []
    for subscription_id in ids:
        try:
            await get_manageable_subscription(
                subscription_repository, user_repository, actor, subscription_id
            )
            locked.append(await lock_live_subscription(subscription_repository, subscription_id))
        except AppError as error:
            results[subscription_id] = classify_bulk_error(error)
    return locked


async def delete_subscription_batch(
    *,
    actor: Actor,
    ids: list[int],
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    revoker: PanelSubscriptionRevoker,
    event_publisher: EventPublisher,
    uow: UnitOfWork,
) -> dict[int, BulkOutcomeResult]:
    results: dict[int, BulkOutcomeResult] = {}
    async with uow:
        locked = await _lock_manageable(
            subscription_repository, user_repository, actor, ids, results
        )
        # revoking access: the panel goes first, under the row locks, so no row
        # says DELETED while its panel user still works
        await revoker.revoke_many(locked)
        for subscription in locked:
            await event_publisher.publish(
                SubscriptionEditedEvent(
                    actor=actor,
                    target=await subscription_owner(user_repository, subscription),
                    action="delete",
                    subscription_id=subscription.id,
                )
            )
            results[subscription.id] = BULK_DONE
    return results


async def extend_subscription_batch(
    *,
    actor: Actor,
    ids: list[int],
    days: int,
    counted_from: dict[int, datetime],
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    lifecycle_service: SubscriptionLifecycleService,
    event_publisher: EventPublisher,
    uow: UnitOfWork,
) -> dict[int, BulkOutcomeResult]:
    """Rows the panel can't extend by days are left out of the answer. `counted_from`
    gets the expiries sent to the panel: if this batch fails after that, it may have
    added the days already."""
    results: dict[int, BulkOutcomeResult] = {}
    extended: list[SubscriptionDto] = []
    now = datetime_now()
    async with uow:
        for subscription in await _lock_manageable(
            subscription_repository, user_repository, actor, ids, results
        ):
            if subscription.is_unlimited:
                results[subscription.id] = _skipped(ErrorCode.SUBSCRIPTION_UNLIMITED)
            elif subscription.expire_at + timedelta(days=days) <= now:
                results[subscription.id] = _skipped(ErrorCode.SUBSCRIPTION_EXPIRE_AT_IN_PAST)
            elif not _needs_own_push(subscription):
                extended.append(subscription)

        if extended:
            # days, not dates: a renewal that wrote its expiry to the panel and waits for
            # the row keeps its paid term there
            counted_from.update({row.id: row.expire_at for row in extended})
            try:
                await remnawave_sdk.users_bulk_actions.bulk_extend_expiration_date(
                    BulkExtendExpirationDateRequestDto(
                        user_ids=[subscription.remnawave_user_id for subscription in extended],
                        extend_days=days,
                    )
                )
            except RemnawavePanelUnavailableError as error:
                # a batch retry would add the days twice; the one-by-one fallback
                # pushes absolute dates, and a record it can't reach is failed
                logger.warning(
                    f"Bulk extend by {days} days got no answer from the panel, the days may "
                    f"be added there: subscriptions {[s.id for s in extended]}, panel users "
                    f"{[s.remnawave_user_id for s in extended]}"
                )
                raise _PanelExtendOutcomeUnknownError from error

        for subscription in extended:
            await subscription_repository.update(
                UpdateSubscriptionDto(
                    subscription_id=subscription.id,
                    expire_at=subscription.expire_at + timedelta(days=days),
                )
            )
            # a hand-set end: the next calendar term counts from its day
            await subscription_repository.set_term_anchor_day(subscription.id, None)
            # the panel brings an EXPIRED user back by itself and sends no webhook
            if subscription.status is SubscriptionStatus.EXPIRED:
                await lifecycle_service.sync_status(subscription.id, SubscriptionStatus.ACTIVE)
            await event_publisher.publish(
                SubscriptionEditedEvent(
                    actor=actor,
                    target=await subscription_owner(user_repository, subscription),
                    action="extend",
                    subscription_id=subscription.id,
                    changed_fields=["expire_at"],
                )
            )
            results[subscription.id] = BULK_DONE
    return results

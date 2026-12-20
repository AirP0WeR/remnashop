from contextlib import suppress
from functools import partial
from typing import ClassVar, cast

from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.actor import Actor
from app.core.bulk_jobs import (
    BulkJobDto,
    create_bulk_job,
    dry_run_job,
    fail_bulk_job,
    queue_bulk_lanes,
    read_bulk_job_for_client,
)
from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission, PermissionPolicy
from app.core.usecase import UseCase
from app.modules.subscriptions.bulk import SUBSCRIPTION_BULK_SCOPE, publish_bulk_finished
from app.modules.subscriptions.dispatch import SubscriptionBulkLaneDispatch
from app.modules.subscriptions.dto import StartSubscriptionBulkJobDto
from app.modules.subscriptions.events import SubscriptionBulkAction, SubscriptionBulkJobEvent
from app.modules.subscriptions.repository import SubscriptionRepository


class _StartSubscriptionBulkJob(UseCase[StartSubscriptionBulkJobDto, BulkJobDto]):
    action: ClassVar[SubscriptionBulkAction]
    required_permission: Permission
    # the single action's permission: each record goes through it in the worker
    item_permission: ClassVar[Permission]
    # an empty filter would select every subscription
    needs_filter: ClassVar[bool]

    def __init__(
        self,
        redis: Redis,
        subscription_repository: SubscriptionRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
        subscription_bulk_lane_dispatch: SubscriptionBulkLaneDispatch,
    ) -> None:
        self._redis = redis
        self._subscription_repository = subscription_repository
        self._uow = uow
        self._event_publisher = event_publisher
        self._subscription_bulk_lane_dispatch = subscription_bulk_lane_dispatch

    def _params(self, data: StartSubscriptionBulkJobDto) -> dict[str, object]:
        return {}

    async def _execute(self, actor: Actor, data: StartSubscriptionBulkJobDto) -> BulkJobDto:
        PermissionPolicy.require(actor, self.item_permission)
        params = {"client_ip": data.client_ip, **self._params(data)}
        if data.ids is not None and data.filter is None:
            ids = data.ids
        elif data.filter is not None and data.ids is None:
            if self.needs_filter and data.filter.is_empty():
                raise ValidationError(
                    "An empty filter would select every subscription",
                    code=ErrorCode.BULK_FILTER_REQUIRED,
                )
            async with self._uow:
                ids = await self._subscription_repository.list_ids(
                    status=data.filter.status,
                    search=data.filter.search,
                    user_id=data.filter.user_id,
                    hide_staff_from=None
                    if PermissionPolicy.has_permission(actor, Permission.ADMINS_MANAGE)
                    else actor.id,
                )
        else:
            raise ValidationError("Pass either ids or a filter", code=ErrorCode.REQUEST_INVALID)
        if data.dry_run:
            return dry_run_job(SUBSCRIPTION_BULK_SCOPE, self.action.value, len(ids))

        job = await create_bulk_job(
            self._redis,
            scope=SUBSCRIPTION_BULK_SCOPE,
            action=self.action.value,
            ids=ids,
            actor=actor,
            permissions=[self.required_permission, self.item_permission],
            params=params,
        )
        job_id = cast(str, job.job_id)
        try:
            async with self._uow:
                await self._event_publisher.publish(
                    SubscriptionBulkJobEvent(
                        actor=actor,
                        phase="started",
                        bulk_action=self.action,
                        job_id=job_id,
                        status=job.status,
                        total=job.total,
                    )
                )
                await self._uow.after_commit(
                    partial(
                        queue_bulk_lanes,
                        self._redis,
                        scope=SUBSCRIPTION_BULK_SCOPE,
                        job_id=job_id,
                        kick=self._subscription_bulk_lane_dispatch.kiq,
                        report=partial(
                            publish_bulk_finished,
                            redis=self._redis,
                            event_publisher=self._event_publisher,
                            uow=self._uow,
                        ),
                    )
                )
        except Exception:
            # no lane handles a job that isn't recorded or failed to queue
            with suppress(RedisError):
                await fail_bulk_job(self._redis, SUBSCRIPTION_BULK_SCOPE, job_id)
            raise
        # lanes may have worked already and the job failed since: the answer names it anyway
        with suppress(RedisError):
            job = await read_bulk_job_for_client(self._redis, SUBSCRIPTION_BULK_SCOPE, job_id)

        logger.info(
            f"{actor.log} Started bulk {self.action.value} of {job.total} subscriptions "
            f"as job '{job_id}'"
        )
        return job


class StartSubscriptionBulkDeleteUseCase(_StartSubscriptionBulkJob):
    required_permission = Permission.SUBSCRIPTIONS_BULK_DELETE
    action = SubscriptionBulkAction.DELETE
    item_permission = Permission.SUBSCRIPTIONS_DELETE
    needs_filter = True


class StartSubscriptionBulkExtendUseCase(_StartSubscriptionBulkJob):
    required_permission = Permission.SUBSCRIPTIONS_BULK_EXTEND
    action = SubscriptionBulkAction.EXTEND
    item_permission = Permission.SUBSCRIPTIONS_UPDATE
    # extending every live subscription is the compensation case
    needs_filter = False

    def _params(self, data: StartSubscriptionBulkJobDto) -> dict[str, object]:
        if data.days is None:
            raise ValidationError("days is required", code=ErrorCode.REQUEST_INVALID)
        return {"days": data.days}

from contextlib import suppress
from functools import partial
from typing import ClassVar, Optional, cast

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
from app.core.enums import Role
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission, PermissionPolicy
from app.core.usecase import UseCase
from app.modules.blacklist import BlacklistRepository
from app.modules.users.bulk import USER_BULK_SCOPE, publish_bulk_finished
from app.modules.users.dispatch import UserBulkLaneDispatch
from app.modules.users.dto import StartUserBulkJobDto, UserBulkAction, UserBulkFilterDto
from app.modules.users.events import UserBulkJobEvent
from app.modules.users.listing import identities_of
from app.modules.users.repository import UserRepository


class _StartUserBulkJob(UseCase[StartUserBulkJobDto, BulkJobDto]):
    action: ClassVar[UserBulkAction]
    required_permission: Permission
    # the single action's permission: each record goes through it in the worker
    item_permission: ClassVar[Permission]
    # an empty filter would select every customer
    needs_filter: ClassVar[bool]
    # a filter selects only customers not yet in the action's end state
    selects_blocked: ClassVar[Optional[bool]] = None

    def __init__(
        self,
        redis: Redis,
        user_repository: UserRepository,
        blacklist_repository: BlacklistRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
        user_bulk_lane_dispatch: UserBulkLaneDispatch,
    ) -> None:
        self._redis = redis
        self._user_repository = user_repository
        self._blacklist_repository = blacklist_repository
        self._uow = uow
        self._event_publisher = event_publisher
        self._user_bulk_lane_dispatch = user_bulk_lane_dispatch

    async def _select(self, data: UserBulkFilterDto) -> list[int]:
        is_blocked = True if data.blocked_by is not None else data.is_blocked
        if self.selects_blocked is not None:
            if is_blocked is not None and is_blocked is not self.selects_blocked:
                return []
            is_blocked = self.selects_blocked
        async with self._uow:
            identities = None
            if data.blocked_by is not None:
                origins = await self._blacklist_repository.identity_origins()
                identities = identities_of(origins, data.blocked_by)
            return await self._user_repository.list_ids(
                # customers only: staff are reached by id, where each record's reach applies
                roles=[Role.USER],
                search=data.search,
                is_blocked=is_blocked,
                created_from=data.created_from,
                created_to=data.created_to,
                has_discount=data.has_discount,
                has_subscription=data.has_subscription,
                is_trial_available=data.is_trial_available,
                identities=identities,
            )

    async def _execute(self, actor: Actor, data: StartUserBulkJobDto) -> BulkJobDto:
        PermissionPolicy.require(actor, self.item_permission)
        if data.ids is not None and data.filter is None:
            ids = data.ids
        elif data.filter is not None and data.ids is None:
            if self.needs_filter and data.filter.is_empty():
                raise ValidationError(
                    "An empty filter would select every customer",
                    code=ErrorCode.BULK_FILTER_REQUIRED,
                )
            ids = await self._select(data.filter)
        else:
            raise ValidationError("Pass either ids or a filter", code=ErrorCode.REQUEST_INVALID)
        if data.dry_run:
            return dry_run_job(USER_BULK_SCOPE, self.action.value, len(ids))

        job = await create_bulk_job(
            self._redis,
            scope=USER_BULK_SCOPE,
            action=self.action.value,
            ids=ids,
            actor=actor,
            permissions=[self.required_permission, self.item_permission],
            params={"client_ip": data.client_ip},
        )
        job_id = cast(str, job.job_id)
        try:
            async with self._uow:
                await self._event_publisher.publish(
                    UserBulkJobEvent(
                        actor=actor,
                        phase="started",
                        bulk_action=self.action,
                        job_id=job_id,
                        status=job.status,
                        total=job.total,
                        ip_address=data.client_ip,
                    )
                )
                await self._uow.after_commit(
                    partial(
                        queue_bulk_lanes,
                        self._redis,
                        scope=USER_BULK_SCOPE,
                        job_id=job_id,
                        kick=self._user_bulk_lane_dispatch.kiq,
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
                await fail_bulk_job(self._redis, USER_BULK_SCOPE, job_id)
            raise
        # lanes may have worked already and the job failed since: the answer names it anyway
        with suppress(RedisError):
            job = await read_bulk_job_for_client(self._redis, USER_BULK_SCOPE, job_id)

        logger.info(
            f"{actor.log} Started bulk {self.action.value} of {job.total} users as job '{job_id}'"
        )
        return job


class StartUserBulkDeleteUseCase(_StartUserBulkJob):
    required_permission = Permission.USERS_BULK_DELETE
    action = UserBulkAction.DELETE
    item_permission = Permission.USERS_DELETE
    needs_filter = True


class StartUserBulkBlockUseCase(_StartUserBulkJob):
    required_permission = Permission.USERS_BULK_BLOCK
    action = UserBulkAction.BLOCK
    item_permission = Permission.USERS_BLOCK
    needs_filter = True
    selects_blocked = False


class StartUserBulkUnblockUseCase(_StartUserBulkJob):
    required_permission = Permission.USERS_BULK_UNBLOCK
    action = UserBulkAction.UNBLOCK
    item_permission = Permission.USERS_UNBLOCK
    # every blocked customer at once is a valid request, though their blacklist entries
    # go with it, manual ones included
    needs_filter = False
    selects_blocked = True

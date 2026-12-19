from functools import partial
from typing import Final, cast

from loguru import logger
from redis.asyncio import Redis
from remnapy import RemnawaveSDK

from app.core.actor import Actor, SyntheticActor
from app.core.bulk_jobs import (
    BulkOutcome,
    BulkOutcomeResult,
    classify_bulk_error,
    read_bulk_job,
    read_bulk_job_actor,
    run_bulk_lane,
)
from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError, NotFoundError, RemnawavePanelUnavailableError
from app.core.ports import EventPublisher
from app.core.usecase import UseCase
from app.modules.subscriptions.bulk import (
    SUBSCRIPTION_BULK_SCOPE,
    delete_subscription_batch,
    extend_subscription_batch,
)
from app.modules.subscriptions.dispatch import SubscriptionBulkLaneDispatch
from app.modules.subscriptions.dto import ExtendSubscriptionDto, RunBulkLaneDto
from app.modules.subscriptions.events import SubscriptionBulkAction, SubscriptionBulkJobEvent
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.revoker import PanelSubscriptionRevoker
from app.modules.subscriptions.usecases.delete_subscription import DeleteSubscriptionUseCase
from app.modules.subscriptions.usecases.extend_subscription import ExtendSubscriptionUseCase
from app.modules.users import UserRepository

_DONE: Final[BulkOutcomeResult] = BulkOutcomeResult(outcome=BulkOutcome.DONE)


class RunSubscriptionBulkLaneUseCase(UseCase[RunBulkLaneDto, None]):
    required_permission = None

    def __init__(
        self,
        redis: Redis,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        revoker: PanelSubscriptionRevoker,
        remnawave_sdk: RemnawaveSDK,
        lifecycle_service: SubscriptionLifecycleService,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
        delete_subscription_use_case: DeleteSubscriptionUseCase,
        extend_subscription_use_case: ExtendSubscriptionUseCase,
        subscription_bulk_lane_dispatch: SubscriptionBulkLaneDispatch,
    ) -> None:
        self._redis = redis
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._revoker = revoker
        self._remnawave_sdk = remnawave_sdk
        self._lifecycle_service = lifecycle_service
        self._event_publisher = event_publisher
        self._uow = uow
        self._delete_subscription_use_case = delete_subscription_use_case
        self._extend_subscription_use_case = extend_subscription_use_case
        self._subscription_bulk_lane_dispatch = subscription_bulk_lane_dispatch

    async def _execute(self, actor: Actor, data: RunBulkLaneDto) -> None:
        try:
            job = await read_bulk_job(self._redis, SUBSCRIPTION_BULK_SCOPE, data.job_id)
        except NotFoundError:
            logger.info(f"Bulk job '{data.job_id}' is gone, skipping its lane {data.lane}")
            return
        requeue = partial(
            self._subscription_bulk_lane_dispatch.kiq, job_id=data.job_id, lane=data.lane
        )
        if SubscriptionBulkAction(job.action) is SubscriptionBulkAction.DELETE:
            finished = await run_bulk_lane(
                self._redis,
                job_id=data.job_id,
                lane=data.lane,
                handle=self._delete_one,
                handle_batch=self._delete_batch,
                requeue=requeue,
            )
        else:
            finished = await run_bulk_lane(
                self._redis,
                job_id=data.job_id,
                lane=data.lane,
                handle=self._extend_one,
                handle_batch=self._extend_batch,
                requeue=requeue,
            )
        if finished is None:
            return

        async with self._uow:
            await self._event_publisher.publish(
                SubscriptionBulkJobEvent(
                    actor=await read_bulk_job_actor(self._redis, data.job_id),
                    phase="finished",
                    bulk_action=SubscriptionBulkAction(finished.action),
                    job_id=data.job_id,
                    total=finished.total,
                    done=finished.done,
                    skipped=finished.skipped,
                    failed=finished.failed,
                )
            )

    async def _delete_batch(
        self, actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        return await delete_subscription_batch(
            actor=actor,
            ids=ids,
            subscription_repository=self._subscription_repository,
            user_repository=self._user_repository,
            revoker=self._revoker,
            event_publisher=self._event_publisher,
            uow=self._uow,
        )

    async def _delete_one(
        self, actor: SyntheticActor, subscription_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        await self._delete_subscription_use_case(actor, subscription_id)
        return _DONE

    async def _extend_batch(
        self, actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        days = cast(int, params["days"])
        batch = await extend_subscription_batch(
            actor=actor,
            ids=ids,
            days=days,
            subscription_repository=self._subscription_repository,
            user_repository=self._user_repository,
            remnawave_sdk=self._remnawave_sdk,
            lifecycle_service=self._lifecycle_service,
            event_publisher=self._event_publisher,
            uow=self._uow,
        )
        results = dict(batch.results)
        # after the batch committed: an error here must not reach the lane, which
        # would run the whole chunk again and extend the committed rows twice
        for subscription_id in batch.in_grace:
            try:
                results[subscription_id] = await self._extend_one(actor, subscription_id, params)
            except RemnawavePanelUnavailableError as error:
                results[subscription_id] = BulkOutcomeResult(
                    outcome=BulkOutcome.FAILED, code=error.code.value
                )
            except AppError as error:
                results[subscription_id] = classify_bulk_error(error)
            except Exception:
                logger.exception(f"Bulk extend of subscription '{subscription_id}' failed")
                results[subscription_id] = BulkOutcomeResult(
                    outcome=BulkOutcome.FAILED, code=ErrorCode.INTERNAL_ERROR.value
                )
        return results

    async def _extend_one(
        self, actor: SyntheticActor, subscription_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        await self._extend_subscription_use_case(
            actor,
            ExtendSubscriptionDto(subscription_id=subscription_id, days=cast(int, params["days"])),
        )
        return _DONE

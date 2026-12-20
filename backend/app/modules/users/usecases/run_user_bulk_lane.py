from functools import partial
from typing import cast

from loguru import logger
from redis.asyncio import Redis

from app.core.actor import Actor, SyntheticActor
from app.core.bulk_jobs import (
    BULK_DONE,
    BatchHandler,
    BulkOutcomeResult,
    ItemHandler,
    read_bulk_job,
    read_bulk_job_actor,
    run_bulk_lane,
)
from app.core.db.uow import UnitOfWork
from app.core.exceptions import NotFoundError
from app.core.ports import EventPublisher
from app.core.usecase import UseCase
from app.modules.blacklist import BlacklistRepository
from app.modules.users.block import blacklist_entries, block_user, unblock_user
from app.modules.users.bulk import USER_BULK_SCOPE, delete_user_batch
from app.modules.users.dispatch import UserBulkLaneDispatch
from app.modules.users.dto import (
    BlockUserDto,
    DeleteUserDto,
    RunUserBulkLaneDto,
    UnblockUserDto,
    UserBulkAction,
)
from app.modules.users.events import UserBulkJobEvent
from app.modules.users.ports import (
    PasskeyRevoker,
    SavedMethodEraser,
    SessionRevoker,
    SubscriptionRevoker,
)
from app.modules.users.repository import UserRepository
from app.modules.users.usecases.block_user import BlockUserUseCase
from app.modules.users.usecases.delete_user import DeleteUserUseCase
from app.modules.users.usecases.unblock_user import UnblockUserUseCase


def _client_ip(params: dict[str, object]) -> str:
    return cast(str, params["client_ip"])


class RunUserBulkLaneUseCase(UseCase[RunUserBulkLaneDto, None]):
    required_permission = None

    def __init__(
        self,
        redis: Redis,
        user_repository: UserRepository,
        session_revoker: SessionRevoker,
        passkey_revoker: PasskeyRevoker,
        saved_method_eraser: SavedMethodEraser,
        subscription_revoker: SubscriptionRevoker,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
        delete_user_use_case: DeleteUserUseCase,
        block_user_use_case: BlockUserUseCase,
        unblock_user_use_case: UnblockUserUseCase,
        blacklist_repository: BlacklistRepository,
        user_bulk_lane_dispatch: UserBulkLaneDispatch,
    ) -> None:
        self._redis = redis
        self._user_repository = user_repository
        self._session_revoker = session_revoker
        self._passkey_revoker = passkey_revoker
        self._saved_method_eraser = saved_method_eraser
        self._subscription_revoker = subscription_revoker
        self._event_publisher = event_publisher
        self._uow = uow
        self._delete_user_use_case = delete_user_use_case
        self._block_user_use_case = block_user_use_case
        self._unblock_user_use_case = unblock_user_use_case
        self._blacklist_repository = blacklist_repository
        self._user_bulk_lane_dispatch = user_bulk_lane_dispatch

    async def _execute(self, actor: Actor, data: RunUserBulkLaneDto) -> None:
        try:
            job = await read_bulk_job(self._redis, USER_BULK_SCOPE, data.job_id)
        except NotFoundError:
            logger.info(f"Bulk job '{data.job_id}' is gone, skipping its lane {data.lane}")
            return
        action = UserBulkAction(job.action)
        handlers: dict[UserBulkAction, tuple[ItemHandler, BatchHandler]] = {
            UserBulkAction.DELETE: (self._delete_one, self._delete_batch),
            UserBulkAction.BLOCK: (self._block_one, self._block_batch),
            UserBulkAction.UNBLOCK: (self._unblock_one, self._unblock_batch),
        }
        handle, handle_batch = handlers[action]
        finished = await run_bulk_lane(
            self._redis,
            job_id=data.job_id,
            lane=data.lane,
            handle=handle,
            handle_batch=handle_batch,
            requeue=partial(self._user_bulk_lane_dispatch.kiq, job_id=data.job_id, lane=data.lane),
        )
        if finished is None:
            return

        async with self._uow:
            await self._event_publisher.publish(
                UserBulkJobEvent(
                    actor=await read_bulk_job_actor(self._redis, data.job_id),
                    phase="finished",
                    bulk_action=action,
                    job_id=data.job_id,
                    status=finished.status,
                    total=finished.total,
                    done=finished.done,
                    skipped=finished.skipped,
                    failed=finished.failed,
                )
            )

    async def _delete_batch(
        self, actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        return await delete_user_batch(
            actor=actor,
            ids=ids,
            client_ip=_client_ip(params),
            user_repository=self._user_repository,
            session_revoker=self._session_revoker,
            passkey_revoker=self._passkey_revoker,
            saved_method_eraser=self._saved_method_eraser,
            event_publisher=self._event_publisher,
            subscription_revoker=self._subscription_revoker,
            uow=self._uow,
        )

    async def _block_batch(
        self, actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        self._block_user_use_case.check_permissions(actor)
        # any record failing rolls the chunk back and the lane goes one by one
        async with self._uow:
            targets = [
                await block_user(
                    user_id,
                    actor=actor,
                    client_ip=_client_ip(params),
                    user_repository=self._user_repository,
                    session_revoker=self._session_revoker,
                    passkey_revoker=self._passkey_revoker,
                    event_publisher=self._event_publisher,
                )
                for user_id in ids
            ]
            # one write per chunk, last: every write rewrites the whole list and
            # holds its row until the commit
            await self._blacklist_repository.add_entries(blacklist_entries(targets))
        return dict.fromkeys(ids, BULK_DONE)

    async def _unblock_batch(
        self, actor: SyntheticActor, ids: list[int], params: dict[str, object]
    ) -> dict[int, BulkOutcomeResult]:
        self._unblock_user_use_case.check_permissions(actor)
        async with self._uow:
            targets = [
                await unblock_user(
                    user_id,
                    actor=actor,
                    client_ip=_client_ip(params),
                    user_repository=self._user_repository,
                    event_publisher=self._event_publisher,
                )
                for user_id in ids
            ]
            await self._blacklist_repository.remove_entries(blacklist_entries(targets))
        return dict.fromkeys(ids, BULK_DONE)

    async def _delete_one(
        self, actor: SyntheticActor, user_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        await self._delete_user_use_case(
            actor, DeleteUserDto(user_id=user_id, client_ip=_client_ip(params))
        )
        return BULK_DONE

    async def _block_one(
        self, actor: SyntheticActor, user_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        await self._block_user_use_case(
            actor, BlockUserDto(user_id=user_id, client_ip=_client_ip(params))
        )
        return BULK_DONE

    async def _unblock_one(
        self, actor: SyntheticActor, user_id: int, params: dict[str, object]
    ) -> BulkOutcomeResult:
        await self._unblock_user_use_case(
            actor, UnblockUserDto(user_id=user_id, client_ip=_client_ip(params))
        )
        return BULK_DONE

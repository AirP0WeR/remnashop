from redis.asyncio import Redis

from app.core.actor import Actor
from app.core.bulk_jobs import BulkJobDto, read_bulk_job_for_client
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.users.bulk import USER_BULK_SCOPE


class GetUserBulkJobUseCase(UseCase[str, BulkJobDto]):
    required_permission = Permission.USERS_VIEW

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def _execute(self, actor: Actor, data: str) -> BulkJobDto:
        return await read_bulk_job_for_client(self._redis, USER_BULK_SCOPE, data)

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.blacklist import BlacklistRepository
from app.modules.users.block import blacklist_entries, unblock_user
from app.modules.users.dto import UnblockUserDto, UserListItemDto
from app.modules.users.listing import detail_roles
from app.modules.users.repository import UserRepository


class UnblockUserUseCase(UseCase[UnblockUserDto, UserListItemDto]):
    required_permission = Permission.USERS_UNBLOCK

    def __init__(
        self,
        user_repository: UserRepository,
        blacklist_repository: BlacklistRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
    ) -> None:
        self._user_repository = user_repository
        self._blacklist_repository = blacklist_repository
        self._uow = uow
        self._event_publisher = event_publisher

    async def _execute(self, actor: Actor, data: UnblockUserDto) -> UserListItemDto:
        async with self._uow:
            target = await unblock_user(
                data.user_id,
                actor=actor,
                client_ip=data.client_ip,
                user_repository=self._user_repository,
                event_publisher=self._event_publisher,
            )
            await self._blacklist_repository.remove_entries(blacklist_entries([target]))
            return await self._user_repository.get_list_item(target.id, detail_roles(actor))

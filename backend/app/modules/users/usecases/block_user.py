from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.blacklist import BlacklistRepository
from app.modules.users.block import blacklist_entries, block_user
from app.modules.users.dto import BlockUserDto, UserListItemDto
from app.modules.users.listing import detail_roles
from app.modules.users.ports import PasskeyRevoker, SessionRevoker
from app.modules.users.repository import UserRepository


class BlockUserUseCase(UseCase[BlockUserDto, UserListItemDto]):
    required_permission = Permission.USERS_BLOCK

    def __init__(
        self,
        user_repository: UserRepository,
        blacklist_repository: BlacklistRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
        session_revoker: SessionRevoker,
        passkey_revoker: PasskeyRevoker,
    ) -> None:
        self._user_repository = user_repository
        self._blacklist_repository = blacklist_repository
        self._uow = uow
        self._event_publisher = event_publisher
        self._session_revoker = session_revoker
        self._passkey_revoker = passkey_revoker

    async def _execute(self, actor: Actor, data: BlockUserDto) -> UserListItemDto:
        async with self._uow:
            target = await block_user(
                data.user_id,
                actor=actor,
                client_ip=data.client_ip,
                user_repository=self._user_repository,
                session_revoker=self._session_revoker,
                passkey_revoker=self._passkey_revoker,
                event_publisher=self._event_publisher,
            )
            await self._blacklist_repository.add_entries(blacklist_entries([target]))
            return await self._user_repository.get_list_item(target.id, detail_roles(actor))

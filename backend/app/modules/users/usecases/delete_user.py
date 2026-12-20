from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.users.dto import DeleteUserDto
from app.modules.users.erase import check_deletable, erase_user
from app.modules.users.ports import (
    PasskeyRevoker,
    SavedMethodEraser,
    SessionRevoker,
    SubscriptionRevoker,
)
from app.modules.users.repository import UserRepository


class DeleteUserUseCase(UseCase[DeleteUserDto, None]):
    required_permission = Permission.USERS_DELETE

    def __init__(
        self,
        user_repository: UserRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
        subscription_revoker: SubscriptionRevoker,
        session_revoker: SessionRevoker,
        passkey_revoker: PasskeyRevoker,
        saved_method_eraser: SavedMethodEraser,
    ) -> None:
        self._user_repository = user_repository
        self._uow = uow
        self._event_publisher = event_publisher
        self._subscription_revoker = subscription_revoker
        self._session_revoker = session_revoker
        self._passkey_revoker = passkey_revoker
        self._saved_method_eraser = saved_method_eraser

    async def _execute(self, actor: Actor, data: DeleteUserDto) -> None:
        async with self._uow:
            target = check_deletable(
                actor, await self._user_repository.find_live_for_update(data.user_id)
            )
            # Panel access goes first and inside the transaction: if the panel
            # call fails, nothing local changes and VPN access isn't orphaned.
            await self._subscription_revoker.revoke_all_by_user(target.id)
            await erase_user(
                target,
                actor=actor,
                client_ip=data.client_ip,
                user_repository=self._user_repository,
                session_revoker=self._session_revoker,
                passkey_revoker=self._passkey_revoker,
                saved_method_eraser=self._saved_method_eraser,
                event_publisher=self._event_publisher,
            )

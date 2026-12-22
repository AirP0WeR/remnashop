from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import Role
from app.core.error_codes import ErrorCode
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.blacklist import BlacklistRepository
from app.modules.users.dto import BindTelegramDto, UserListItemDto
from app.modules.users.events import TelegramIdChangedEvent
from app.modules.users.listing import detail_roles
from app.modules.users.ports import SessionRevoker
from app.modules.users.repository import UserRepository
from app.modules.users.visibility import assert_manageable, get_visible_target


class BindTelegramIdUseCase(UseCase[BindTelegramDto, UserListItemDto]):
    required_permission = Permission.USERS_TELEGRAM_BIND

    def __init__(
        self,
        user_repository: UserRepository,
        session_revoker: SessionRevoker,
        blacklist_repository: BlacklistRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
    ) -> None:
        self._user_repository = user_repository
        self._session_revoker = session_revoker
        self._blacklist_repository = blacklist_repository
        self._uow = uow
        self._event_publisher = event_publisher

    async def _execute(self, actor: Actor, data: BindTelegramDto) -> UserListItemDto:
        async with self._uow:
            target = await get_visible_target(
                self._user_repository, actor, data.user_id, for_update=True
            )
            assert_manageable(actor, target, allow_self=True)
            # a Telegram on it would sign in past the issued login, its expiry and its revocation
            if target.is_review_account:
                raise PermissionDeniedError(
                    "The site review account can't be linked to Telegram",
                    code=ErrorCode.REVIEW_ACCOUNT_RESTRICTED,
                )
            # a staff Telegram signs into the dashboard: it is linked by proving it,
            # through the OAuth connect flow, not typed in; the owner may type their own
            is_owner_self = actor.role is Role.OWNER and target.id == actor.id
            if target.is_privileged and not is_owner_self:
                raise ValidationError(
                    "A staff account links Telegram by signing in with it",
                    code=ErrorCode.STAFF_TELEGRAM_BIND_REFUSED,
                )
            if target.telegram_id == data.telegram_id:
                return await self._user_repository.get_list_item(
                    target.id, detail_roles(actor, target.id)
                )
            if await self._blacklist_repository.is_blacklisted_telegram_id(data.telegram_id):
                raise ValidationError(
                    "Telegram ID is blacklisted", code=ErrorCode.TELEGRAM_ID_BLACKLISTED
                )
            updated = await self._user_repository.set_telegram_id(target.id, data.telegram_id)
            if target.telegram_id is not None:
                # whoever got in through the replaced Telegram doesn't stay signed in
                await self._session_revoker.revoke_all_by_user(
                    target.id, keep_session_id=data.current_session_id
                )
            await self._event_publisher.publish(
                TelegramIdChangedEvent(
                    actor=actor,
                    action="link",
                    target=updated,
                    previous_telegram_id=target.telegram_id,
                    ip_address=data.client_ip,
                )
            )
            return await self._user_repository.get_list_item(
                updated.id, detail_roles(actor, updated.id)
            )

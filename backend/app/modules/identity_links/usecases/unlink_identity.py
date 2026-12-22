from loguru import logger

from app.core.db.uow import UnitOfWork
from app.core.enums import OAuthProvider, SessionAudience
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.identity_links.dto import IdentityKind, UnlinkIdentityDto, can_edit_identity
from app.modules.identity_links.events import SignInMethodUnlinkedEvent
from app.modules.oauth import OAuthIdentityRepository
from app.modules.users import SessionRevoker, UserDto, UserRepository


class UnlinkIdentityUseCase(UseCase[UnlinkIdentityDto, None, UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        user_repository: UserRepository,
        oauth_identity_repository: OAuthIdentityRepository,
        session_revoker: SessionRevoker,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._user_repository = user_repository
        self._oauth_identity_repository = oauth_identity_repository
        self._session_revoker = session_revoker
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, user: UserDto, data: UnlinkIdentityDto) -> None:
        kind = data.kind
        if not can_edit_identity(user, kind):
            raise PermissionDeniedError(
                "Staff change this sign-in method in the dashboard",
                code=ErrorCode.PERMISSION_DENIED,
            )
        async with self._uow:
            # the row lock serializes concurrent unlinks, so one method always survives
            fresh = await self._user_repository.find_live_for_update(user.id)
            if fresh is None:
                raise NotFoundError("User not found", code=ErrorCode.USER_NOT_FOUND)
            providers = [
                identity.provider
                for identity in await self._oauth_identity_repository.list_by_user(fresh.id)
            ]
            linked = {
                IdentityKind.TELEGRAM: fresh.telegram_id is not None,
                IdentityKind.EMAIL: fresh.email is not None,
                IdentityKind.GOOGLE: OAuthProvider.GOOGLE in providers,
                IdentityKind.YANDEX: OAuthProvider.YANDEX in providers,
            }
            if not linked[kind]:
                return
            remaining = sum(linked.values())
            if remaining <= 1:
                raise ConflictError(
                    "Can't unlink the last sign-in method", code=ErrorCode.LAST_SIGN_IN_METHOD
                )
            if kind is IdentityKind.TELEGRAM:
                await self._user_repository.clear_telegram_id(fresh.id)
            elif kind is IdentityKind.EMAIL:
                await self._user_repository.set_email(fresh.id, None)
            else:
                await self._oauth_identity_repository.delete_by_user_and_provider(
                    fresh.id, OAuthProvider(kind.value)
                )
            # whoever got in through the unlinked method doesn't stay signed in
            await self._session_revoker.revoke_all_by_user(
                fresh.id,
                keep_session_id=data.current_session_id,
                audience=SessionAudience.CABINET,
            )
            await self._event_publisher.publish(
                SignInMethodUnlinkedEvent(user=fresh, kind=kind, ip_address=data.client_ip)
            )
        logger.info(f"{fresh.log} Unlinked sign-in method '{kind}'")

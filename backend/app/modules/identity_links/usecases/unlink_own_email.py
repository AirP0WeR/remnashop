from loguru import logger

from app.core.db.uow import UnitOfWork
from app.core.enums import SessionAudience
from app.core.error_codes import ErrorCode
from app.core.exceptions import NotFoundError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.identity_links.dto import IdentityKind, UnlinkOwnEmailDto
from app.modules.identity_links.events import SignInMethodUnlinkedEvent
from app.modules.users import SessionRevoker, UserDto, UserRepository


class UnlinkOwnEmailUseCase(UseCase[UnlinkOwnEmailDto, None, UserDto]):
    """From the dashboard, where an email is never the way in: the last one may go too."""

    required_permission = Permission.OWN_ACCOUNT_MANAGE

    def __init__(
        self,
        user_repository: UserRepository,
        session_revoker: SessionRevoker,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._user_repository = user_repository
        self._session_revoker = session_revoker
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, actor: UserDto, data: UnlinkOwnEmailDto) -> None:
        async with self._uow:
            fresh = await self._user_repository.find_live_for_update(actor.id)
            if fresh is None:
                raise NotFoundError("User not found", code=ErrorCode.USER_NOT_FOUND)
            if fresh.email is None:
                return
            await self._user_repository.set_email(fresh.id, None)
            await self._session_revoker.revoke_all_by_user(
                fresh.id, audience=SessionAudience.CABINET
            )
            await self._event_publisher.publish(
                SignInMethodUnlinkedEvent(
                    user=fresh, kind=IdentityKind.EMAIL, ip_address=data.client_ip
                )
            )
        logger.info(f"{actor.log} Unlinked own email")

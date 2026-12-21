from typing import Optional

from app.core.actor import Actor
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, NotFoundError
from app.core.ports import EventPublisher
from app.modules.users.dto import UserDto
from app.modules.users.events import UserDeletedEvent
from app.modules.users.ports import PasskeyRevoker, SavedMethodEraser, SessionRevoker
from app.modules.users.repository import UserRepository


def check_deletable(actor: Actor, target: Optional[UserDto]) -> UserDto:
    if target is None:
        raise NotFoundError("User not found", code=ErrorCode.USER_NOT_FOUND)
    if not target.is_customer:
        raise ConflictError("Target is not a deletable user", code=ErrorCode.USER_NOT_DELETABLE)
    if target.id == actor.id:
        raise ConflictError("Cannot delete your own account", code=ErrorCode.CANNOT_DELETE_SELF)
    return target


async def erase_user(
    target: UserDto,
    *,
    actor: Actor,
    client_ip: str,
    user_repository: UserRepository,
    session_revoker: SessionRevoker,
    passkey_revoker: PasskeyRevoker,
    saved_method_eraser: SavedMethodEraser,
    event_publisher: EventPublisher,
) -> None:
    # panel access is the caller's, revoked before this
    await session_revoker.revoke_all_by_user(target.id)
    await passkey_revoker.delete_all_by_user(target.id)
    await saved_method_eraser.delete_all_by_user(target.id)
    deleted = await user_repository.anonymize(target.id)
    if deleted is None:
        raise NotFoundError("User not found", code=ErrorCode.USER_NOT_FOUND)
    await event_publisher.publish(
        UserDeletedEvent(actor=actor, target=target, ip_address=client_ip)
    )

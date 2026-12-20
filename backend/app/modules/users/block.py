from collections.abc import Iterable

from app.core.actor import Actor
from app.core.error_codes import ErrorCode
from app.core.exceptions import NotFoundError
from app.core.ports import EventPublisher
from app.modules.blacklist import BlacklistKind
from app.modules.users.dto import UserDto
from app.modules.users.events import AdminChangedEvent, UserBlockChangedEvent
from app.modules.users.ports import PasskeyRevoker, SessionRevoker
from app.modules.users.repository import UserRepository
from app.modules.users.visibility import assert_manageable, get_visible_target


def blacklist_entries(targets: Iterable[UserDto]) -> dict[BlacklistKind, list[str]]:
    entries: dict[BlacklistKind, list[str]] = {kind: [] for kind in BlacklistKind}
    for target in targets:
        if target.telegram_id is not None:
            entries[BlacklistKind.TELEGRAM_ID].append(str(target.telegram_id))
        if target.email is not None:
            entries[BlacklistKind.EMAIL].append(target.email)
    return entries


async def block_user(
    user_id: int,
    *,
    actor: Actor,
    client_ip: str,
    user_repository: UserRepository,
    session_revoker: SessionRevoker,
    passkey_revoker: PasskeyRevoker,
    event_publisher: EventPublisher,
) -> UserDto:
    # the blacklist entries are the caller's, written in the same transaction;
    # staff are visible only with ADMINS_MANAGE, the same gate as a demotion
    target = await get_visible_target(user_repository, actor, user_id, for_update=True)
    assert_manageable(actor, target)

    if target.is_admin:
        # same teardown as DemoteAdminUseCase: otherwise unblocking would
        # hand back a working admin login, passkeys and live sessions
        await user_repository.demote_from_admin(user_id)
        await passkey_revoker.delete_all_by_user(user_id)
        await session_revoker.revoke_all_by_user(user_id)
        await event_publisher.publish(
            AdminChangedEvent(actor=actor, action="demote", target=target, ip_address=client_ip)
        )
    updated = await user_repository.set_blocked(user_id, True)
    if updated is None:
        raise NotFoundError(f"User {user_id} not found", code=ErrorCode.USER_NOT_FOUND)
    await event_publisher.publish(
        UserBlockChangedEvent(actor=actor, action="block", target=updated, ip_address=client_ip)
    )
    return updated


async def unblock_user(
    user_id: int,
    *,
    actor: Actor,
    client_ip: str,
    user_repository: UserRepository,
    event_publisher: EventPublisher,
) -> UserDto:
    # the blacklist entries are the caller's, as in block_user
    target = await get_visible_target(user_repository, actor, user_id, for_update=True)
    assert_manageable(actor, target)

    updated = await user_repository.set_blocked(user_id, False)
    if updated is None:
        raise NotFoundError(f"User {user_id} not found", code=ErrorCode.USER_NOT_FOUND)
    await event_publisher.publish(
        UserBlockChangedEvent(actor=actor, action="unblock", target=updated, ip_address=client_ip)
    )
    return updated

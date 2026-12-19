from typing import Final

from app.core.actor import Actor
from app.core.bulk_jobs import BULK_DONE, BulkOutcomeResult, classify_bulk_error
from app.core.db.uow import UnitOfWork
from app.core.exceptions import AppError
from app.core.ports import EventPublisher
from app.modules.users.dto import UserDto
from app.modules.users.erase import check_deletable, erase_user
from app.modules.users.ports import (
    PasskeyRevoker,
    SavedMethodEraser,
    SessionRevoker,
    SubscriptionRevoker,
)
from app.modules.users.repository import UserRepository

USER_BULK_SCOPE: Final[str] = "users"


async def delete_user_batch(
    *,
    actor: Actor,
    ids: list[int],
    client_ip: str,
    user_repository: UserRepository,
    session_revoker: SessionRevoker,
    passkey_revoker: PasskeyRevoker,
    saved_method_eraser: SavedMethodEraser,
    event_publisher: EventPublisher,
    subscription_revoker: SubscriptionRevoker,
    uow: UnitOfWork,
) -> dict[int, BulkOutcomeResult]:
    results: dict[int, BulkOutcomeResult] = {}
    deletable: list[UserDto] = []
    async with uow:
        for user_id in ids:
            try:
                deletable.append(
                    check_deletable(actor, await user_repository.find_live_for_update(user_id))
                )
            except AppError as error:
                results[user_id] = classify_bulk_error(error)
        if deletable:
            # revoking access: the panel goes first, under the row locks, so no
            # account is gone while its VPN still works
            await subscription_revoker.revoke_all_by_users([target.id for target in deletable])
        for target in deletable:
            await erase_user(
                target,
                actor=actor,
                client_ip=client_ip,
                user_repository=user_repository,
                session_revoker=session_revoker,
                passkey_revoker=passkey_revoker,
                saved_method_eraser=saved_method_eraser,
                event_publisher=event_publisher,
            )
            results[target.id] = BULK_DONE
    return results

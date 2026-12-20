from app.core.actor import SyntheticActor
from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission, PermissionPolicy, expand_token_scopes
from app.modules.api_tokens import ApiTokenRepository
from app.modules.users.repository import UserRepository


class BulkAuthority:
    """Whether the one who started a bulk job may still go on with it: the job runs on a
    snapshot of their permissions, and a revoked token or a dismissed admin must not."""

    def __init__(
        self,
        user_repository: UserRepository,
        api_token_repository: ApiTokenRepository,
        uow: UnitOfWork,
    ) -> None:
        self._user_repository = user_repository
        self._api_token_repository = api_token_repository
        self._uow = uow

    async def holds(self, initiator: SyntheticActor, permissions: list[Permission]) -> bool:
        async with self._uow:
            if initiator.token_id is not None:
                token = await self._api_token_repository.find_active_by_id(initiator.token_id)
                held = expand_token_scopes(token.scopes) if token is not None else set()
            else:
                user = await self._user_repository.find_by_id(initiator.id)
                held = (
                    PermissionPolicy.effective_permissions(user)
                    if user is not None
                    and user.is_privileged
                    and not user.is_blocked
                    # the job reaches other staff by the role it was started with
                    and user.role >= initiator.role
                    else set()
                )
        return held.issuperset(permissions)

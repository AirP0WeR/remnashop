from dataclasses import dataclass
from typing import Any, Final, Optional, Protocol, runtime_checkable

from app.core.enums import Role


@runtime_checkable
class Actor(Protocol):
    id: int
    role: Role
    name: str
    permission_grants: Optional[list[str]]
    permission_revokes: Optional[list[str]]
    # identity only, for the audit trail; None for an API token
    login: Optional[str]
    email: Optional[str]
    telegram_id: Optional[int]
    username: Optional[str]

    @property
    def is_privileged(self) -> bool: ...

    @property
    def is_system(self) -> bool: ...

    @property
    def log(self) -> str: ...


@dataclass
class SyntheticActor:
    id: int
    role: Role
    name: str
    is_privileged: bool
    log: str
    permission_grants: Optional[list[str]] = None
    permission_revokes: Optional[list[str]] = None
    login: Optional[str] = None
    email: Optional[str] = None
    telegram_id: Optional[int] = None
    username: Optional[str] = None
    # the API token behind the actor, whose id is always 0
    token_id: Optional[int] = None

    @property
    def is_system(self) -> bool:
        return self.role == Role.SYSTEM


SYSTEM_ACTOR: Final[SyntheticActor] = SyntheticActor(
    id=-1, role=Role.SYSTEM, name=Role.SYSTEM.name, is_privileged=True, log="[SYSTEM]"
)


def actor_user_id(actor: Actor) -> Optional[int]:
    # an API token (0) and SYSTEM (-1) have no users row to reference
    return actor.id if actor.id > 0 else None


def snapshot_actor(actor: Actor) -> dict[str, object]:
    # permissions.py imports this module at its top
    from app.core.security.permissions import PermissionPolicy  # noqa: PLC0415

    return {
        "id": actor.id,
        "role": actor.role.value,
        "name": actor.name,
        "is_privileged": actor.is_privileged,
        "log": actor.log,
        "permission_grants": sorted(PermissionPolicy.effective_permissions(actor)),
        "permission_revokes": None,
        "login": actor.login,
        "email": actor.email,
        "telegram_id": actor.telegram_id,
        "username": actor.username,
        "token_id": actor.token_id if isinstance(actor, SyntheticActor) else None,
    }


def restore_actor(data: dict[str, object]) -> SyntheticActor:
    from app.core.security.permissions import Permission  # noqa: PLC0415

    fields: dict[str, Any] = dict(data)
    fields["role"] = Role(fields["role"])
    # the role default still applies on top of grants: revoke the rest so the
    # restored actor holds exactly the permissions it had at snapshot time
    fields["permission_revokes"] = sorted(set(Permission) - set(fields["permission_grants"]))
    return SyntheticActor(**fields)

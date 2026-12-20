from datetime import timedelta
from typing import Any, Final, Optional

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.actor import SyntheticActor, restore_actor, snapshot_actor
from app.core.db.uow import UnitOfWork
from app.core.enums import Role
from app.core.security.permissions import Permission
from app.core.utils.time import datetime_now
from app.modules.api_tokens import ApiTokenRepository
from app.modules.api_tokens.dto import CreateApiTokenDto
from app.modules.users import BulkAuthority
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository

_PERMISSIONS: Final[list[Permission]] = [Permission.USERS_BULK_BLOCK, Permission.USERS_BLOCK]
_GRANTS: Final[list[str]] = [permission.value for permission in _PERMISSIONS]


@pytest.fixture
def authority(session: AsyncSession) -> BulkAuthority:
    return BulkAuthority(UserRepository(session), ApiTokenRepository(session), UnitOfWork(session))


@pytest.mark.parametrize(
    ("fields", "held"),
    [
        ({"role": Role.ADMIN, "permission_grants": _GRANTS}, True),
        ({"role": Role.OWNER}, True),
        ({"role": Role.ADMIN, "permission_grants": _GRANTS[:1]}, False),
        ({"role": Role.ADMIN, "permission_grants": _GRANTS[1:]}, False),
        ({"role": Role.ADMIN, "permission_grants": _GRANTS, "is_blocked": True}, False),
        ({"role": Role.USER, "permission_grants": _GRANTS}, False),
    ],
)
async def test_staff_hold_authority_by_their_current_row(
    session: AsyncSession, authority: BulkAuthority, fields: dict[str, Any], held: bool
) -> None:
    login = "staff" if fields["role"] is not Role.USER else None
    user = await UserRepository(session).create(CreateUserDto(name="Staff", login=login, **fields))

    initiator = restore_actor(snapshot_actor(user))

    assert await authority.holds(initiator, _PERMISSIONS) is held


async def test_a_demoted_owner_does_not_go_on_as_an_owner(
    session: AsyncSession, authority: BulkAuthority
) -> None:
    users = UserRepository(session)
    user = await users.create(
        CreateUserDto(name="Staff", login="staff", role=Role.ADMIN, permission_grants=_GRANTS)
    )
    as_owner = SyntheticActor(
        id=user.id, role=Role.OWNER, name="Staff", is_privileged=True, log="[staff]"
    )

    assert not await authority.holds(as_owner, _PERMISSIONS)


async def test_a_missing_account_holds_nothing(authority: BulkAuthority) -> None:
    gone = SyntheticActor(
        id=2_000_000_000, role=Role.OWNER, name="Gone", is_privileged=True, log="[gone]"
    )

    assert not await authority.holds(gone, _PERMISSIONS)


@pytest.mark.parametrize(
    ("scopes", "expires_in", "revoked", "held"),
    [
        (_GRANTS, None, False, True),
        (["*"], timedelta(days=1), False, True),
        (_GRANTS[:1], None, False, False),
        (_GRANTS, timedelta(seconds=-1), False, False),
        (_GRANTS, None, True, False),
    ],
)
async def test_a_token_holds_authority_by_its_current_row(
    session: AsyncSession,
    authority: BulkAuthority,
    scopes: list[str],
    expires_in: Optional[timedelta],
    revoked: bool,
    held: bool,
) -> None:
    tokens = ApiTokenRepository(session)
    token = await tokens.create(
        CreateApiTokenDto(
            name="ci",
            scopes=scopes,
            token_hash="hash",
            created_by_user_id=None,
            expires_at=datetime_now() + expires_in if expires_in is not None else None,
        )
    )
    if revoked:
        await tokens.revoke_by_id(token.id)
    initiator = SyntheticActor(
        id=0,
        role=Role.USER,
        name="API Token: ci",
        is_privileged=True,
        log="[api_token:ci]",
        permission_grants=_GRANTS,
        token_id=token.id,
    )

    assert await authority.holds(restore_actor(snapshot_actor(initiator)), _PERMISSIONS) is held

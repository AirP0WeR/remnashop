import datetime
from datetime import timedelta, timezone
from typing import Any, AsyncIterator, Optional

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role, SessionAudience
from app.core.security import create_access_token, hash_refresh_token
from app.core.security.permissions import Permission, expand_token_scopes
from app.core.utils.time import datetime_now
from app.modules.auth.dto import CreateSessionDto
from app.modules.auth.repository import SessionRepository
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository
from tests.fakes.container import make_test_container

_URL = f"{API_V1}/settings/cabinet-auth/review-access"


@pytest.fixture
async def client(
    session: AsyncSession, config: AppConfig, api_app: FastAPI
) -> AsyncIterator[httpx.AsyncClient]:
    container: AsyncContainer = make_test_container(session, config)
    api_app.state.dishka_container = container
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client
    await container.close()


async def _bearer(
    user_id: int,
    session_repository: SessionRepository,
    config: AppConfig,
    audience: SessionAudience,
) -> dict[str, str]:
    session = await session_repository.create(
        CreateSessionDto(
            user_id=user_id,
            refresh_token_hash=hash_refresh_token(f"refresh-{user_id}-{audience}"),
            ip_address="127.0.0.1",
            user_agent=None,
            expires_at=datetime.datetime.now(timezone.utc) + timedelta(days=30),
            audience=audience,
        )
    )
    token = create_access_token(user_id, session.id, config.jwt_secret.get_secret_value())
    return {"Authorization": f"Bearer {token}"}


async def _staff_headers(
    user_repository: UserRepository,
    session_repository: SessionRepository,
    uow: UnitOfWork,
    config: AppConfig,
    role: Role = Role.OWNER,
    permission_revokes: Optional[list[str]] = None,
) -> dict[str, str]:
    async with uow:
        user = await user_repository.create(
            CreateUserDto(
                login=f"reviewstaff{role.name.lower()}",
                name="staff",
                role=role,
                language=Locale.EN,
                permission_revokes=permission_revokes,
            )
        )
    return await _bearer(user.id, session_repository, config, SessionAudience.DASHBOARD)


@pytest.fixture
async def owner(
    user_repository: UserRepository,
    session_repository: SessionRepository,
    uow: UnitOfWork,
    config: AppConfig,
) -> dict[str, str]:
    return await _staff_headers(user_repository, session_repository, uow, config)


async def _issue(client: httpx.AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    response = await client.post(f"{_URL}/actions/issue", headers=headers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_issue_creates_one_flagged_customer_and_returns_credentials(
    client: httpx.AsyncClient, owner: dict[str, str], user_repository: UserRepository
) -> None:
    body = await _issue(client, owner)

    assert body["enabled"] is True
    assert body["login"].startswith("review-")
    assert body["password"]
    expires_at = datetime.datetime.fromisoformat(body["expires_at"])
    assert abs(expires_at - (datetime_now() + timedelta(days=30))) < timedelta(minutes=1)
    account = await user_repository.find_review_account()
    assert account is not None and account.name == "Проверка магазина"
    assert (await client.get(_URL, headers=owner)).json() == body


async def test_reissue_keeps_the_customer_and_changes_the_password(
    client: httpx.AsyncClient, owner: dict[str, str], user_repository: UserRepository
) -> None:
    first = await _issue(client, owner)
    account = await user_repository.find_review_account()

    second = await _issue(client, owner)

    assert second["password"] != first["password"]
    again = await user_repository.find_review_account()
    assert account is not None and again is not None and again.id == account.id


async def test_reissue_revokes_the_review_accounts_sessions(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
) -> None:
    await _issue(client, owner)
    account = await user_repository.find_review_account()
    assert account is not None
    cabinet = await _bearer(account.id, session_repository, config, SessionAudience.CABINET)
    assert (await client.get(f"{API_V1}/users/me", headers=cabinet)).status_code == 200

    await _issue(client, owner)

    assert (await client.get(f"{API_V1}/users/me", headers=cabinet)).status_code == 401


async def test_reissue_after_the_account_was_deleted_creates_a_new_one(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    await _issue(client, owner)
    old = await user_repository.find_review_account()
    assert old is not None
    async with uow:
        await user_repository.anonymize(old.id)

    await _issue(client, owner)

    new = await user_repository.find_review_account()
    assert new is not None and new.id != old.id


async def test_access_reads_off_once_the_account_is_deleted(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    await _issue(client, owner)
    account = await user_repository.find_review_account()
    assert account is not None
    async with uow:
        await user_repository.anonymize(account.id)

    assert (await client.get(_URL, headers=owner)).json()["enabled"] is False


async def test_revoke_clears_credentials_and_sessions(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
) -> None:
    await _issue(client, owner)
    account = await user_repository.find_review_account()
    assert account is not None
    cabinet = await _bearer(account.id, session_repository, config, SessionAudience.CABINET)

    deleted = await client.delete(_URL, headers=owner)

    assert deleted.status_code == 204
    body = (await client.get(_URL, headers=owner)).json()
    assert (body["enabled"], body["login"], body["password"]) == (False, None, None)
    assert (await client.get(f"{API_V1}/users/me", headers=cabinet)).status_code == 401


async def test_recurring_consent_is_set_and_cleared_by_revoke(
    client: httpx.AsyncClient, owner: dict[str, str]
) -> None:
    assert (await _issue(client, owner))["recurring_consent"] is False

    patched = await client.patch(_URL, headers=owner, json={"recurring_consent": True})

    assert patched.status_code == 200, patched.text
    assert patched.json()["recurring_consent"] is True
    assert (await _issue(client, owner))["recurring_consent"] is True
    assert (await client.delete(_URL, headers=owner)).status_code == 204
    assert (await client.get(_URL, headers=owner)).json()["recurring_consent"] is False


async def test_review_access_needs_its_permission(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    uow: UnitOfWork,
    config: AppConfig,
) -> None:
    admin = await _staff_headers(
        user_repository,
        session_repository,
        uow,
        config,
        role=Role.ADMIN,
        permission_revokes=[
            Permission.CABINET_REVIEW_ACCESS_VIEW.value,
            Permission.CABINET_REVIEW_ACCESS_ISSUE.value,
            Permission.CABINET_REVIEW_ACCESS_UPDATE.value,
        ],
    )

    assert (await client.get(_URL, headers=admin)).status_code == 403
    assert (await client.post(f"{_URL}/actions/issue", headers=admin)).status_code == 403
    patched = await client.patch(_URL, headers=admin, json={"recurring_consent": True})
    assert patched.status_code == 403
    token = expand_token_scopes(["*"])
    assert Permission.CABINET_REVIEW_ACCESS_VIEW not in token
    assert Permission.CABINET_REVIEW_ACCESS_ISSUE not in token
    assert Permission.CABINET_REVIEW_ACCESS_UPDATE not in token

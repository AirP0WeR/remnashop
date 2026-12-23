import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.models import OAuthSettings
from app.core.enums import Role
from app.modules.auth import owner_setup_code
from app.modules.users import CreateUserDto, UserRepository

_PASSWORD = "Sup3rSecurePassword12345"


@pytest.fixture
async def client(test_container: AsyncContainer, api_app: FastAPI) -> httpx.AsyncClient:
    api_app.state.dishka_container = test_container
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api_app), base_url="http://testserver"
    )


async def _bootstrap(client: httpx.AsyncClient, **extra: str) -> httpx.Response:
    return await client.post(
        f"{API_V1}/auth/bootstrap", json={"login": "owner", "password": _PASSWORD, **extra}
    )


async def test_a_stranger_cannot_become_the_owner(
    client: httpx.AsyncClient, user_repository: UserRepository
) -> None:
    assert (await _bootstrap(client)).status_code == 422
    for wrong in ("AAAA-BBBB-CCCC-DDDD", "", "\u0430"):
        response = await _bootstrap(client, setup_code=wrong)
        assert response.status_code == 403
        assert response.json()["code"] == "SETUP_CODE_INVALID"
    assert not await user_repository.exists_with_role(Role.OWNER)


async def test_a_stranger_cannot_claim_a_migrated_owner(
    client: httpx.AsyncClient, user_repository: UserRepository, session: AsyncSession
) -> None:
    owner = await user_repository.create(CreateUserDto(name="o", role=Role.OWNER))
    await session.merge(OAuthSettings(id=1, owner_claim_pending=True))
    await session.flush()

    assert (await _bootstrap(client, setup_code="AAAA")).status_code == 403
    reloaded = await user_repository.find_by_id(owner.id)
    assert reloaded is not None and reloaded.login is None


async def test_the_code_is_accepted_however_it_was_typed(
    client: httpx.AsyncClient, config: AppConfig
) -> None:
    code = owner_setup_code(config.jwt_secret.get_secret_value())
    typed = f" {code.lower().replace('-', ' ')} "
    assert (await _bootstrap(client, setup_code=typed)).status_code == 201


async def test_the_code_is_useless_once_the_owner_exists(
    client: httpx.AsyncClient, config: AppConfig
) -> None:
    code = owner_setup_code(config.jwt_secret.get_secret_value())
    assert (await _bootstrap(client, setup_code=code)).status_code == 201
    assert (await _bootstrap(client, setup_code=code)).status_code == 409


def test_the_code_depends_on_the_secret() -> None:
    assert owner_setup_code("a" * 32) != owner_setup_code("b" * 32)

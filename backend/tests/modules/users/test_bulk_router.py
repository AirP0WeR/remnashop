import datetime
from datetime import timedelta, timezone
from typing import AsyncIterator

import httpx
import pytest
from dishka import AsyncContainer, Provider, Scope, provide
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.uow import UnitOfWork
from app.core.security import hash_refresh_token
from app.modules.api_tokens.dto import CreateApiTokenDto
from app.modules.api_tokens.repository import ApiTokenRepository
from app.modules.users.dispatch import UserBulkLaneDispatch
from app.modules.users.dto import CreateUserDto, RunUserBulkLaneDto
from app.modules.users.repository import UserRepository
from app.modules.users.usecases import RunUserBulkLaneUseCase
from tests.fakes.container import make_test_container
from tests.fakes.dispatch import RecordingDispatch


class _LanesProvider(Provider):
    scope = Scope.APP

    def __init__(self, lanes: RecordingDispatch) -> None:
        super().__init__()
        self._lanes = lanes

    @provide
    def get_lanes(self) -> UserBulkLaneDispatch:
        return self._lanes


@pytest.fixture
def lanes() -> RecordingDispatch:
    return RecordingDispatch()


@pytest.fixture
async def container(
    session: AsyncSession, config: AppConfig, lanes: RecordingDispatch
) -> AsyncIterator[AsyncContainer]:
    container = make_test_container(session, config, _LanesProvider(lanes))
    yield container
    await container.close()


@pytest.fixture
async def client(container: AsyncContainer, api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    api_app.state.dishka_container = container
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def _token(session: AsyncSession, uow: UnitOfWork, scopes: list[str]) -> dict[str, str]:
    secret = f"users-bulk-token-{'-'.join(scopes)}"
    async with uow:
        await ApiTokenRepository(session).create(
            CreateApiTokenDto(
                name="bulk",
                token_hash=hash_refresh_token(secret),
                scopes=scopes,
                created_by_user_id=None,
                expires_at=datetime.datetime.now(timezone.utc) + timedelta(days=1),
            )
        )
    return {"Authorization": f"Bearer {secret}"}


async def test_token_with_wildcard_can_bulk_delete(
    client: httpx.AsyncClient,
    container: AsyncContainer,
    lanes: RecordingDispatch,
    session: AsyncSession,
    uow: UnitOfWork,
    user_repository: UserRepository,
) -> None:
    headers = await _token(session, uow, ["*"])
    async with uow:
        customer = await user_repository.create(CreateUserDto(name="Bulk victim"))

    started = await client.post(
        f"{API_V1}/users/bulk/delete", headers=headers, json={"ids": [customer.id]}
    )

    assert started.status_code == 202
    body = started.json()
    assert (body["action"], body["status"], body["total"]) == ("delete", "QUEUED", 1)
    while lanes.messages:
        async with container() as request:
            lane = await request.get(RunUserBulkLaneUseCase)
            await lane.system(RunUserBulkLaneDto(**lanes.messages.pop(0)))
    polled = await client.get(f"{API_V1}/users/bulk/jobs/{body['job_id']}", headers=headers)
    assert polled.status_code == 200
    assert (polled.json()["status"], polled.json()["done"]) == ("DONE", 1)
    stored = await user_repository.find_by_id(customer.id)
    assert stored is not None and stored.deleted_at is not None


async def test_empty_filter_for_bulk_block_is_400(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(f"{API_V1}/users/bulk/block", headers=headers, json={"filter": {}})

    assert response.status_code == 400
    assert response.json()["code"] == "BULK_FILTER_REQUIRED"


async def test_duplicate_ids_are_422(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(
        f"{API_V1}/users/bulk/unblock", headers=headers, json={"ids": [1, 1]}
    )

    assert response.status_code == 422


@pytest.mark.parametrize("user_id", [0, 2_147_483_648])
async def test_out_of_range_ids_are_422(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork, user_id: int
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(
        f"{API_V1}/users/bulk/block", headers=headers, json={"ids": [user_id]}
    )

    assert response.status_code == 422


@pytest.mark.parametrize("payload", [{"ids": [1], "dryrun": True}, {"filter": {"isBlocked": True}}])
async def test_unknown_fields_are_422(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork, payload: dict[str, object]
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(f"{API_V1}/users/bulk/unblock", headers=headers, json=payload)

    assert response.status_code == 422

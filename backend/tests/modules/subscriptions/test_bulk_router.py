import datetime
from datetime import timedelta, timezone
from typing import AsyncIterator

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.uow import UnitOfWork
from app.core.security import hash_refresh_token
from app.core.security.permissions import Permission
from app.modules.api_tokens.dto import CreateApiTokenDto
from app.modules.api_tokens.repository import ApiTokenRepository
from tests.fakes.container import make_test_container


@pytest.fixture
async def client(
    session: AsyncSession, config: AppConfig, api_app: FastAPI
) -> AsyncIterator[httpx.AsyncClient]:
    container: AsyncContainer = make_test_container(session, config)
    api_app.state.dishka_container = container
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c
    await container.close()


async def _token(session: AsyncSession, uow: UnitOfWork, scopes: list[str]) -> dict[str, str]:
    secret = f"bulk-token-{'-'.join(scopes)}"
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


async def test_token_with_wildcard_starts_bulk_extend(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, ["*"])

    started = await client.post(
        f"{API_V1}/subscriptions/bulk/extend",
        headers=headers,
        json={"ids": [1, 2, 3], "days": 5},
    )

    assert started.status_code == 202
    body = started.json()
    assert body["status"] == "QUEUED"
    assert body["total"] == 3
    polled = await client.get(f"{API_V1}/subscriptions/bulk/jobs/{body['job_id']}", headers=headers)
    assert polled.status_code == 200
    assert polled.json()["job_id"] == body["job_id"]


async def test_second_bulk_job_is_409(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, ["*"])
    payload = {"ids": [1], "days": 1}

    first = await client.post(f"{API_V1}/subscriptions/bulk/extend", headers=headers, json=payload)
    second = await client.post(f"{API_V1}/subscriptions/bulk/extend", headers=headers, json=payload)

    assert first.status_code == 202
    assert second.status_code == 409


async def test_unknown_job_is_404(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.get(f"{API_V1}/subscriptions/bulk/jobs/nope", headers=headers)

    assert response.status_code == 404


async def test_more_than_500_ids_is_422(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(
        f"{API_V1}/subscriptions/bulk/delete",
        headers=headers,
        json={"ids": list(range(1, 502))},
    )

    assert response.status_code == 422


async def test_duplicate_ids_are_422(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(
        f"{API_V1}/subscriptions/bulk/delete", headers=headers, json={"ids": [1, 1]}
    )

    assert response.status_code == 422


async def test_token_without_single_permission_gets_403(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork
) -> None:
    headers = await _token(session, uow, [Permission.SUBSCRIPTIONS_BULK_DELETE.value])

    response = await client.post(
        f"{API_V1}/subscriptions/bulk/delete", headers=headers, json={"ids": [1]}
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        {"ids": [0]},
        {"ids": [2_147_483_648]},
        {"filter": {"status": "ACTIVE", "user_id": 2_147_483_648}},
    ],
)
async def test_out_of_range_ids_are_422(
    client: httpx.AsyncClient, session: AsyncSession, uow: UnitOfWork, payload: dict[str, object]
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(
        f"{API_V1}/subscriptions/bulk/delete", headers=headers, json=payload
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("action", "payload"),
    [
        ("extend", {"ids": [1], "days": 1, "dryrun": True}),
        ("extend", {"filter": {"userid": 1}, "days": 1}),
        ("delete", {"filter": {"status": "ACTIVE", "user": 1}}),
    ],
)
async def test_unknown_fields_are_422(
    client: httpx.AsyncClient,
    session: AsyncSession,
    uow: UnitOfWork,
    action: str,
    payload: dict[str, object],
) -> None:
    headers = await _token(session, uow, ["*"])

    response = await client.post(
        f"{API_V1}/subscriptions/bulk/{action}", headers=headers, json=payload
    )

    assert response.status_code == 422

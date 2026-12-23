from datetime import timedelta
from typing import AsyncIterator, Final

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.models import EventOutboxEntry, SupportMessage, SupportTicket
from app.core.enums import Role, SessionAudience
from app.core.security import create_access_token, hash_refresh_token
from app.core.security.permissions import TOKEN_GRANTABLE_PERMISSIONS
from app.core.utils.time import datetime_now
from app.modules.account_merge.repository import AccountMergeRepository
from app.modules.auth.dto import CreateSessionDto
from app.modules.auth.repository import SessionRepository
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository

QUEUE: Final[str] = f"{API_V1}/support/tickets"
MINE: Final[str] = QUEUE + "/me"
QUESTION: Final[dict[str, str]] = {"subject": "Access", "body": " My question "}


@pytest.fixture
async def client(
    api_app: FastAPI, test_container: AsyncContainer
) -> AsyncIterator[httpx.AsyncClient]:
    api_app.state.dishka_container = test_container
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api_app), base_url="http://testserver"
    ) as client:
        yield client


@pytest.fixture
async def headers(
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
    session: AsyncSession,
) -> dict[str, dict[str, str]]:
    result = {}
    for name, role, audience in (
        ("alice", Role.USER, SessionAudience.CABINET),
        ("bob", Role.USER, SessionAudience.CABINET),
        ("owner", Role.OWNER, SessionAudience.DASHBOARD),
        ("admin", Role.ADMIN, SessionAudience.DASHBOARD),
        ("reader", Role.ADMIN, SessionAudience.DASHBOARD),
        ("review", Role.USER, SessionAudience.CABINET),
    ):
        user = await user_repository.create(
            CreateUserDto(
                name=name,
                role=role,
                is_review_account=name == "review",
                login="ticket" + name,
                permission_grants=["SUPPORT_TICKETS_VIEW", "SUPPORT_TICKETS_DETAIL_VIEW"]
                if name == "reader"
                else None,
            )
        )
        login = await session_repository.create(
            CreateSessionDto(
                user_id=user.id,
                refresh_token_hash=hash_refresh_token(name),
                ip_address="127.0.0.1",
                user_agent=None,
                expires_at=datetime_now() + timedelta(days=1),
                audience=audience,
            )
        )
        token = create_access_token(user.id, login.id, config.jwt_secret.get_secret_value())
        result[name] = {"Authorization": f"Bearer {token}"}
    await session.commit()
    return result


async def switch(
    client: httpx.AsyncClient, headers: dict[str, dict[str, str]], enabled: bool = True
) -> None:
    result = await client.patch(
        f"{API_V1}/settings/shop",
        headers=headers["owner"],
        json={"support_tickets_enabled": enabled},
    )
    assert result.status_code == 200, result.text
    for name in ["alice", "review"]:
        settings = await client.get(f"{API_V1}/shop/public-settings", headers=headers[name])
        assert settings.json()["support_tickets_enabled"] is (enabled and name == "alice")


async def test_opt_in_and_session_boundaries(
    client: httpx.AsyncClient, headers: dict[str, dict[str, str]]
) -> None:
    alice = headers["alice"]
    assert (await client.get(MINE)).status_code == 401
    assert (await client.post(MINE, headers=alice, json=QUESTION)).status_code == 403
    await switch(client, headers)
    assert (await client.post(MINE, headers=headers["review"], json=QUESTION)).status_code == 403
    assert (await client.get(MINE, headers=headers["owner"])).status_code == 403
    assert (await client.get(QUEUE, headers=alice)).status_code == 403
    assert (await client.get(QUEUE, headers=headers["admin"])).status_code == 403
    assert not any(p.name.startswith("SUPPORT_TICKETS_") for p in TOKEN_GRANTABLE_PERMISSIONS)
    opened = await client.post(
        MINE, headers=alice, json={**QUESTION, "user_id": 999, "staff": True}
    )
    assert opened.status_code == 201, opened.text
    ticket = opened.json()
    assert ticket["user_id"] != 999
    url = f"{MINE}/{ticket['id']}"
    assert (await client.get(MINE, headers=headers["bob"])).json()["items"] == []
    assert (await client.get(url, headers=headers["bob"])).status_code == 404
    assert (
        await client.post(url + "/messages", headers=headers["bob"], json={"body": "Other"})
    ).status_code == 404
    await switch(client, headers, False)
    assert (await client.get(url, headers=alice)).status_code == 403
    assert (
        await client.post(url + "/messages", headers=alice, json={"body": "Text"})
    ).status_code == 403
    assert (await client.get(QUEUE, headers=headers["owner"])).json()["total"] == 1


async def test_conversation_queue_close_and_audit(
    client: httpx.AsyncClient, headers: dict[str, dict[str, str]], session: AsyncSession
) -> None:
    await switch(client, headers)
    customer, staff = headers["alice"], headers["owner"]
    ticket = (await client.post(MINE, headers=customer, json=QUESTION)).json()
    tid = ticket["id"]
    url = f"{QUEUE}/{tid}"
    own = f"{MINE}/{tid}"
    reply = {"body": "Staff answer"}
    assert (await client.post(url + "/messages", headers=staff, json=reply)).status_code == 204
    conversation = (await client.get(own, headers=customer)).json()
    assert conversation["ticket"]["answered"]
    assert [(m["staff"], m["body"]) for m in conversation["items"]] == [
        (False, "My question"),
        (True, "Staff answer"),
    ]
    other = (await client.post(MINE, headers=headers["bob"], json=QUESTION)).json()
    queue = (await client.get(QUEUE + "?page_size=1", headers=staff)).json()
    assert queue["total"] == 2 and queue["items"] == [other]
    assert (
        await client.post(
            own + "/messages", headers=customer, json={"body": "Thanks", "staff": True}
        )
    ).status_code == 204
    latest = (await client.get(url + "?page_size=1", headers=staff)).json()
    assert not latest["ticket"]["answered"]
    assert (
        latest["total"] == 3
        and latest["items"][0]["body"] == "Thanks"
        and not latest["items"][0]["staff"]
    )
    assert (await client.get(url + "?page_size=1&page=2", headers=staff)).json()["items"][0][
        "staff"
    ]
    for _ in range(2):
        assert (await client.post(url + "/actions/close", headers=staff)).status_code == 204
    assert (await client.get(own, headers=customer)).json()["ticket"]["closed"]
    for path, actor in [(own, customer), (url, staff)]:
        assert (await client.post(path + "/messages", headers=actor, json=reply)).status_code == 409
    audit = list(
        await session.scalars(
            select(EventOutboxEntry)
            .where(EventOutboxEntry.event_type == "SupportTicketChangedEvent")
            .order_by(EventOutboxEntry.id)
        )
    )
    assert [entry.payload["action"] for entry in audit] == ["reply", "close"]
    assert all(
        "Staff answer" not in str(entry.payload) and "Access" not in str(entry.payload)
        for entry in audit
    )


async def test_validation_and_shared_write_limit(
    client: httpx.AsyncClient, headers: dict[str, dict[str, str]]
) -> None:
    await switch(client, headers)
    actor = headers["alice"]
    for invalid in [
        {"subject": " "},
        {"body": "  "},
        {"body": "x" * 3001},
        {"subject": "bad\x00input"},
    ]:
        assert (
            await client.post(MINE, headers=actor, json={**QUESTION, **invalid})
        ).status_code == 422
    opened = await client.post(MINE, headers=actor, json=QUESTION)
    path = f"{MINE}/{opened.json()['id']}/messages"
    for _ in range(3):
        assert (await client.post(path, headers=actor, json={"body": "Hello"})).status_code == 204
    assert (await client.post(MINE, headers=actor, json=QUESTION)).status_code == 429
    assert (await client.post(MINE, headers=headers["bob"], json=QUESTION)).status_code == 201


async def test_merge_and_anonymization(
    client: httpx.AsyncClient,
    headers: dict[str, dict[str, str]],
    session: AsyncSession,
    user_repository: UserRepository,
) -> None:
    await switch(client, headers)
    a, b = [
        (await client.post(MINE, headers=headers[key], json=QUESTION)).json()
        for key in ["alice", "bob"]
    ]
    await AccountMergeRepository(session).reassign(a["user_id"], b["user_id"], {})
    await user_repository.anonymize(a["user_id"])
    await session.commit()
    assert (await client.get(MINE, headers=headers["bob"])).json()["total"] == 2
    await user_repository.anonymize(b["user_id"])
    await session.commit()
    assert await session.scalar(select(SupportTicket)) is None
    assert await session.scalar(select(SupportMessage)) is None


async def test_read_only_grants(
    client: httpx.AsyncClient, headers: dict[str, dict[str, str]]
) -> None:
    await switch(client, headers)
    ticket = (await client.post(MINE, headers=headers["alice"], json=QUESTION)).json()
    path = f"{QUEUE}/{ticket['id']}"
    reader = headers["reader"]
    for url in (path, QUEUE):
        assert (await client.get(url, headers=reader)).status_code == 200
    assert (
        await client.post(path + "/messages", headers=reader, json={"body": "Hello"})
    ).status_code == 403
    assert (await client.post(path + "/actions/close", headers=reader)).status_code == 403
    assert (await client.get(f"{QUEUE}/3000000000", headers=reader)).status_code == 422

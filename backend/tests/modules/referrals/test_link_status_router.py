from typing import AsyncIterator

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import API_V1
from app.core.enums import ReferralLinkMode
from app.modules.referrals.dto import UpdateReferralSettingsDto
from app.modules.referrals.repository import ReferralRepository
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository

URL = f"{API_V1}/referrals/links"


@pytest.fixture
async def client(
    test_container: AsyncContainer, api_app: FastAPI
) -> AsyncIterator[httpx.AsyncClient]:
    api_app.state.dishka_container = test_container
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def test_a_link_is_invalid_only_in_the_one_time_mode(
    client: httpx.AsyncClient, session: AsyncSession, user_repository: UserRepository
) -> None:
    owner = await user_repository.create(CreateUserDto(name="o", telegram_id=991_001))

    permanent = await client.get(f"{URL}/{owner.referral_code}")
    await ReferralRepository(session).update_settings(
        UpdateReferralSettingsDto(link_mode=ReferralLinkMode.ONE_TIME)
    )
    one_time = await client.get(f"{URL}/{owner.referral_code}")

    assert permanent.status_code == 200
    assert permanent.json() == {"valid": True}
    assert one_time.json() == {"valid": False}


async def test_a_malformed_code_is_refused(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"{URL}/bad-code!")).status_code == 422

from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.models import EventOutboxEntry, RecurringConsent, Transaction
from app.core.db.uow import UnitOfWork
from app.core.enums import (
    PaymentMethodKind,
    PurchaseChannel,
    Role,
    SessionAudience,
    TransactionStatus,
)
from app.core.security import create_access_token, hash_refresh_token
from app.core.utils.time import datetime_now
from app.modules.auth.dto import CreateSessionDto
from app.modules.recurring_payments.repository import RecurringPaymentRepository
from app.modules.saved_methods import SavedMethodRepository
from app.modules.saved_methods.dto import RemoveSavedMethodDto
from app.modules.saved_methods.usecases import RemoveOwnSavedMethodUseCase
from app.modules.users import UserDto, UserRepository
from app.modules.users.dto import CreateUserDto
from tests.fakes.container import make_test_container
from tests.modules.loyalty.factories import paid_order
from tests.modules.saved_methods.factories import add_mandate, save_card


@dataclass
class Api:
    client: httpx.AsyncClient
    session: AsyncSession
    buyer: UserDto
    headers: dict[str, str]
    cards: SavedMethodRepository
    recurring: RecurringPaymentRepository
    container: AsyncContainer

    async def listed(self) -> list[dict[str, Any]]:
        response = await self.client.get(f"{API_V1}/saved-methods/me", headers=self.headers)
        assert response.status_code == 200
        assert response.json()["total"] == len(response.json()["items"])
        return list(response.json()["items"])

    async def remove(self, method_id: int) -> httpx.Response:
        return await self.client.delete(
            f"{API_V1}/saved-methods/me/{method_id}", headers=self.headers
        )


async def _sign_in(
    session: AsyncSession, session_repository: Any, config: AppConfig, user: UserDto
) -> dict[str, str]:
    signed_in = await session_repository.create(
        CreateSessionDto(
            user_id=user.id,
            refresh_token_hash=hash_refresh_token(uuid4().hex),
            ip_address="127.0.0.1",
            user_agent=None,
            expires_at=datetime_now() + timedelta(days=1),
            audience=SessionAudience.CABINET,
        )
    )
    token = create_access_token(user.id, signed_in.id, config.jwt_secret.get_secret_value())
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def api(
    session: AsyncSession,
    session_repository: Any,
    user_repository: UserRepository,
    config: AppConfig,
    api_app: FastAPI,
) -> AsyncIterator[Api]:
    container = make_test_container(session, config)
    api_app.state.dishka_container = container
    buyer = await user_repository.create(CreateUserDto(name="cards", telegram_id=944_001))
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield Api(
            client=client,
            session=session,
            buyer=buyer,
            headers=await _sign_in(session, session_repository, config, buyer),
            cards=SavedMethodRepository(session),
            recurring=RecurringPaymentRepository(session),
            container=container,
        )
    await container.close()


# the shop has no YooKassa settings here at all: the list works with the feature off
async def test_the_list_groups_copies_and_names_their_subscriptions(api) -> None:
    older = await save_card(api.session, api.buyer.id)
    newest = await save_card(
        api.session, api.buyer.id, one_tap=True, provider_method_id="secret-token"
    )
    sbp = await save_card(api.session, api.buyer.id, kind=PaymentMethodKind.SBP, last4=None)
    first = await add_mandate(api.session, api.buyer.id, older.id)
    second = await add_mandate(api.session, api.buyer.id, newest.id)
    await add_mandate(api.session, api.buyer.id, sbp.id, enabled=False)

    items = await api.listed()

    assert items == [
        {
            "id": sbp.id,
            "kind": "SBP",
            "last4": None,
            "expiry_month": 8,
            "expiry_year": 2028,
            "one_tap": False,
            "auto_renew_subscription_ids": [],
        },
        {
            "id": newest.id,
            "kind": "BANK_CARD",
            "last4": "4444",
            "expiry_month": 8,
            "expiry_year": 2028,
            "one_tap": True,
            "auto_renew_subscription_ids": sorted([first, second]),
        },
    ]
    assert "secret-token" not in str(items)


async def test_one_tap_of_any_copy_counts_for_the_card(api) -> None:
    await save_card(api.session, api.buyer.id, one_tap=True)
    await save_card(api.session, api.buyer.id, one_tap=False)

    assert [item["one_tap"] for item in await api.listed()] == [True]


async def test_removing_a_card_ends_every_renewal_on_it(api, user_repository) -> None:
    older = await save_card(api.session, api.buyer.id)
    newest = await save_card(api.session, api.buyer.id, one_tap=True)
    kept = await save_card(api.session, api.buyer.id, last4="5555")
    renewed = [
        await add_mandate(api.session, api.buyer.id, older.id),
        await add_mandate(api.session, api.buyer.id, newest.id),
    ]
    other_card = await add_mandate(api.session, api.buyer.id, kept.id)

    response = await api.remove(newest.id)

    assert response.status_code == 204
    assert [card.id for card in await api.cards.list_by_user(api.buyer.id)] == [kept.id]
    for subscription_id in renewed:
        mandate = await api.recurring.get(subscription_id)
        assert mandate is not None
        assert not mandate.enabled and mandate.customer_disabled
        assert mandate.saved_method_id is None and mandate.consent_id is None
        consent = await api.session.scalar(
            select(RecurringConsent)
            .where(RecurringConsent.subscription_id == subscription_id)
            .execution_options(populate_existing=True)
        )
        assert consent is not None and consent.revoked_at is not None
        assert consent.revoked_channel == "CABINET"
    untouched = await api.recurring.get(other_card)
    assert untouched is not None and untouched.enabled

    entry = await api.session.scalar(
        select(EventOutboxEntry).where(EventOutboxEntry.event_type == "SavedMethodRemovedEvent")
    )
    assert entry is not None
    assert entry.payload["last4"] == "4444"
    assert sorted(entry.payload["subscription_ids"]) == sorted(renewed)
    assert "method-token" not in str(entry.payload)


async def test_a_foreign_and_a_missing_card_answer_the_same(api, user_repository) -> None:
    other = await user_repository.create(CreateUserDto(name="other", telegram_id=944_002))
    theirs = await save_card(api.session, other.id)

    foreign, missing = await api.remove(theirs.id), await api.remove(2_000_000_000)

    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["code"] == missing.json()["code"] == "SAVED_METHOD_NOT_FOUND"
    assert foreign.json()["detail"].replace(str(theirs.id), "") == missing.json()["detail"].replace(
        "2000000000", ""
    )
    assert await api.cards.find(theirs.id) is not None


async def test_a_failed_removal_changes_nothing(api, monkeypatch) -> None:
    # committed: the failure below rolls back everything that isn't
    async with UnitOfWork(api.session):
        card = await save_card(api.session, api.buyer.id)
        subscription_id = await add_mandate(api.session, api.buyer.id, card.id)

    async def broken(self: SavedMethodRepository, ids: list[int]) -> int:
        raise RuntimeError("database is gone")

    monkeypatch.setattr(SavedMethodRepository, "delete", broken)
    async with api.container() as scope:
        use_case = await scope.get(RemoveOwnSavedMethodUseCase)
        with pytest.raises(RuntimeError):
            await use_case(
                api.buyer,
                RemoveSavedMethodDto(
                    method_id=card.id, channel=PurchaseChannel.BOT, client_ip=None
                ),
            )

    mandate = await api.recurring.get(subscription_id)
    assert mandate is not None and mandate.enabled and mandate.consent_id is not None


async def test_a_card_with_a_charge_in_flight_stays(api) -> None:
    async with UnitOfWork(api.session):
        card = await save_card(api.session, api.buyer.id)
        subscription_id = await add_mandate(api.session, api.buyer.id, card.id)
        order_id = await paid_order(api.session, api.buyer.id, "100")
        await api.session.execute(
            update(Transaction)
            .where(Transaction.id == order_id)
            .values(
                status=TransactionStatus.PENDING,
                saved_method_id=card.id,
                saved_charge_at=datetime_now(),
            )
        )

    response = await api.remove(card.id)

    assert response.status_code == 409
    assert response.json()["code"] == "SAVED_METHOD_CHARGING"
    assert [item["id"] for item in await api.listed()] == [card.id]
    mandate = await api.recurring.get(subscription_id)
    assert mandate is not None and mandate.enabled and mandate.consent_id is not None


async def test_a_staff_member_manages_only_their_own_cards(
    api, user_repository, session_repository, config
) -> None:
    await save_card(api.session, api.buyer.id)
    admin = await user_repository.create(
        CreateUserDto(name="admin", login="card-admin", role=Role.ADMIN)
    )
    staff = replace(api, headers=await _sign_in(api.session, session_repository, config, admin))

    assert await staff.listed() == []


async def test_without_a_session_nothing_is_listed(api) -> None:
    assert (await api.client.get(f"{API_V1}/saved-methods/me")).status_code == 401

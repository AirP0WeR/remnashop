import json
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.core.db.models import RecurringPayment, Subscription, Transaction
from app.core.enums import (
    PaymentGatewayType,
    PaymentMethodKind,
    PurchaseChannel,
    TransactionStatus,
)
from app.core.utils.time import datetime_now
from app.modules.recurring_payments.dto import SetRecurringPaymentDto
from app.modules.recurring_payments.policy import ConsentChannel
from app.modules.saved_methods import CardLabelDto, SavedMethodRepository
from app.modules.transactions.fulfillment import settle_verified_payment
from app.modules.transactions.gateways.base import ProviderPayment
from tests.fakes.dispatch import RecordingDispatch
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.recurring import fulfil
from tests.modules.recurring_payments.harness import new_subscription, paid_order_with_consent

pytestmark = pytest.mark.usefixtures("production_session_mode")


def _payment(order, **overrides) -> ProviderPayment:
    return replace(
        ProviderPayment(
            paid=True,
            amount=order.final_price,
            currency="RUB",
            reference=order.idempotency_key,
            provider_payment_id="yk-card",
            status=TransactionStatus.PAID,
            payment_method=PaymentMethodKind.BANK_CARD,
            saved_payment_method_id="yk-card",
            payment_method_shop_id="1000",
            card=CardLabelDto(last4="4444", expiry_month=8, expiry_year=2028),
        ),
        **overrides,
    )


async def _pending(case, transaction_repository, uow, *, consent=True):
    order = await paid_order_with_consent(
        case, transaction_repository, uow, consent=consent, saved=False
    )
    async with uow:
        await transaction_repository.mark_status(order.id, TransactionStatus.PENDING)
    return await transaction_repository.get_by_id(order.id)


async def _settle(order, payment, transaction_repository, user_repository, uow) -> bool:
    return await settle_verified_payment(
        order,
        payment,
        transaction_repository=transaction_repository,
        user_repository=user_repository,
        event_publisher=RecordingEventPublisher(),
        uow=uow,
        dispatch=RecordingDispatch(),
        saved_method_repository=SavedMethodRepository(transaction_repository.session),
    )


async def test_paid_order_with_consent_creates_a_card(
    case, transaction_repository, user_repository, uow
) -> None:
    order = await _pending(case, transaction_repository, uow)

    assert await _settle(order, _payment(order), transaction_repository, user_repository, uow)

    paid = await transaction_repository.get_by_id(order.id)
    card = await SavedMethodRepository(uow.session).find(paid.saved_method_id)
    assert card is not None
    assert (card.user_id, card.shop_id, card.provider_method_id) == (
        case.user.id,
        "1000",
        "yk-card",
    )
    assert (card.kind, card.last4, card.expiry_month, card.expiry_year) == (
        PaymentMethodKind.BANK_CARD,
        "4444",
        8,
        2028,
    )
    assert card.one_tap is False


async def test_paid_order_without_consent_saves_nothing(
    case, transaction_repository, user_repository, uow
) -> None:
    order = await _pending(case, transaction_repository, uow, consent=False)

    assert await _settle(order, _payment(order), transaction_repository, user_repository, uow)

    assert (await transaction_repository.get_by_id(order.id)).saved_method_id is None


async def test_settling_twice_creates_one_card(
    case, transaction_repository, user_repository, uow
) -> None:
    cards = SavedMethodRepository(uow.session)
    before = len(await cards.list_by_user(case.user.id))
    order = await _pending(case, transaction_repository, uow)

    await _settle(order, _payment(order), transaction_repository, user_repository, uow)
    await _settle(order, _payment(order), transaction_repository, user_repository, uow)

    assert len(await cards.list_by_user(case.user.id)) == before + 1


async def _second_mandate(case, subscription_repository, session, uow) -> int:
    other = await new_subscription(case, subscription_repository, uow, case.source.plan_snapshot)
    mandate = await case.repository.get(case.subscription.id)
    async with uow:
        session.add(
            RecurringPayment(
                subscription_id=other.id,
                saved_method_id=mandate.saved_method_id,
                shop_id=mandate.shop_id,
                enabled=True,
                next_attempt_at=datetime_now() + timedelta(days=20),
            )
        )
    return other.id


async def test_terminal_refusal_detaches_only_its_subscription(
    case, subscription_repository, session, uow
) -> None:
    other_id = await _second_mandate(case, subscription_repository, session, uow)
    card_id = (await case.repository.get(case.subscription.id)).saved_method_id
    case.provider.status = "canceled"
    case.provider.cancellation_reason = "card_expired"

    await case.worker.system(case.subscription.id)

    assert (await case.repository.get(case.subscription.id)).saved_method_id is None
    assert (await case.repository.get(other_id)).saved_method_id == card_id


async def test_debit_without_a_card_sends_nothing(case, session, uow) -> None:
    card_id = (await case.repository.get(case.subscription.id)).saved_method_id
    async with uow:
        await SavedMethodRepository(session).delete([card_id])

    await case.worker.system()

    assert not case.provider.posts


async def test_card_removed_between_the_claim_and_the_request_sends_nothing(
    case, session, uow, monkeypatch
) -> None:
    async def gone(self, method_id: int) -> None:
        return None

    monkeypatch.setattr(SavedMethodRepository, "find", gone)

    await case.worker.system()

    mandate = await case.repository.get(case.subscription.id)
    assert not case.provider.posts
    assert mandate.pending_transaction_id is None and mandate.submitted_at is None


async def test_recurring_poll_fills_a_migrated_label(
    case, transaction_repository, session, uow
) -> None:
    cards = SavedMethodRepository(session)
    card_id = (await case.repository.get(case.subscription.id)).saved_method_id
    assert (await cards.find(card_id)).last4 is None

    await case.worker.system()

    card = await cards.find(card_id)
    assert (card.last4, card.expiry_month, card.expiry_year) == ("4444", 8, 2028)
    assert json.loads(case.provider.posts[0].content)["payment_method_id"] == "method-token"
    assert len(await cards.list_by_user(case.user.id)) == 1


async def test_a_second_subscription_renews_with_the_same_card(
    case, transaction_repository, subscription_repository, session, uow
) -> None:
    order = await paid_order_with_consent(case, transaction_repository, uow, saved=False)
    card_id = (await case.repository.get(case.subscription.id)).saved_method_id
    other = await new_subscription(case, subscription_repository, uow, case.source.plan_snapshot)
    async with uow:
        await transaction_repository.attach_saved_method(order.id, card_id)
        await fulfil(session, order.id, other.id)
        await session.execute(
            update(Subscription)
            .where(Subscription.id == other.id)
            .values(expire_at=datetime_now() + timedelta(minutes=30))
        )
        await session.execute(
            update(Transaction)
            .where(Transaction.id == order.id)
            .values(created_at=datetime_now() - timedelta(days=30))
        )

    mandate = await case.repository.get(other.id)
    assert mandate.enabled and mandate.saved_method_id == card_id and mandate.shop_id == "1000"

    await case.worker.system(case.subscription.id)
    await case.worker.system(other.id)

    tokens = [json.loads(post.content)["payment_method_id"] for post in case.provider.posts]
    assert tokens == ["method-token", "method-token"]


async def _one_tap_shop(case, uow, value: str = "true") -> None:
    async with uow:
        await case.gateways.update_settings(PaymentGatewayType.YOOKASSA, {"one_tap_enabled": value})


@pytest.mark.parametrize("enabled", ["true", "false"])
async def test_switching_on_auto_renewal_allows_one_tap_where_the_terms_said_so(
    case, session, uow, enabled
) -> None:
    await _one_tap_shop(case, uow, enabled)
    off = SetRecurringPaymentDto(
        subscription_id=case.subscription.id, enabled=False, channel=PurchaseChannel.BOT
    )
    await case.set_state(case.user, off)
    state = await case.get_state(case.user, case.subscription.id)

    await case.set_state(case.user, replace(off, enabled=True, terms_id=state.terms.terms_id))

    card_id = (await case.repository.get(case.subscription.id)).saved_method_id
    card = await SavedMethodRepository(session).find(card_id)
    assert state.terms.one_tap is (enabled == "true")
    assert card.one_tap is (enabled == "true")


@pytest.mark.parametrize("revoked", [False, True])
async def test_a_fulfilled_consent_allows_one_tap_unless_withdrawn(
    case, transaction_repository, session, uow, revoked
) -> None:
    order = await paid_order_with_consent(case, transaction_repository, uow, one_tap=True)
    async with uow:
        if revoked:
            await case.repository.revoke_consent_id(
                order.recurring_consent_id, channel=ConsentChannel.CABINET
            )
        await fulfil(session, order.id, case.subscription.id)

    paid = await transaction_repository.get_by_id(order.id)
    card = await SavedMethodRepository(session).find(paid.saved_method_id)
    assert card.one_tap is not revoked


async def test_a_consent_without_the_card_line_opens_no_one_tap(
    case, transaction_repository, session, uow
) -> None:
    order = await paid_order_with_consent(case, transaction_repository, uow)
    async with uow:
        await fulfil(session, order.id, case.subscription.id)

    paid = await transaction_repository.get_by_id(order.id)
    assert (await SavedMethodRepository(session).find(paid.saved_method_id)).one_tap is False

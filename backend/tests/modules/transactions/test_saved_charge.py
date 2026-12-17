import json
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import Any, Optional
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import update

from app.core.db.models import Transaction
from app.core.enums import DiscountSource, PaymentGatewayType, TransactionStatus
from app.core.utils.time import datetime_now
from app.modules.gateways.repository import GatewayRepository
from app.modules.saved_methods import SavedMethodDto, SavedMethodRepository
from app.modules.transactions.dto import HandleWebhookDto, TransactionDto, WebhookRequest
from app.modules.transactions.events import SavedChargeUnknownEvent, TransactionCanceledEvent
from app.modules.transactions.gateways.base import PaymentHttpClient
from app.modules.transactions.gateways.factory import PaymentGatewayFactory
from app.modules.transactions.saved_charge import SavedChargeOutcome, SavedMethodCharge
from app.modules.transactions.usecases import (
    HandlePaymentWebhookUseCase,
    SettleSavedChargesUseCase,
)
from tests.fakes.dispatch import RecordingDispatch
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.payment_texts import FixedPaymentTexts
from tests.fakes.recurring import make_recurring_lifecycle
from tests.modules.recurring_payments.harness import FakeYooKassa
from tests.modules.saved_methods.factories import save_card
from tests.modules.transactions.test_repository import _order_dto


@dataclass
class ChargeCase:
    charge: SavedMethodCharge
    sweep: SettleSavedChargesUseCase
    webhook: HandlePaymentWebhookUseCase
    provider: FakeYooKassa
    dispatch: RecordingDispatch
    events: RecordingEventPublisher
    cards: SavedMethodRepository
    card: SavedMethodDto
    transactions: Any
    users: Any
    uow: Any
    user_id: int
    plan_id: int

    async def order(self, **overrides: Any) -> TransactionDto:
        dto = replace(
            _order_dto(user_id=self.user_id, plan_id=self.plan_id, idempotency_key=uuid4().hex),
            gateway_account="1000",
            saved_method_id=self.card.id,
            saved_charge_at=datetime_now(),
            **overrides,
        )
        async with self.uow:
            return await self.transactions.create(dto)

    async def status(self, order: TransactionDto) -> TransactionStatus:
        return (await self.reload(order)).status

    async def reload(self, order: TransactionDto) -> TransactionDto:
        async with self.uow:
            return await self.transactions.get_by_id_for_update(order.id)

    async def age(self, order: TransactionDto, by: timedelta) -> None:
        async with self.uow:
            await self.transactions.session.execute(
                update(Transaction)
                .where(Transaction.id == order.id)
                .values(saved_charge_at=datetime_now() - by)
            )

    async def notify(self, payment_id: str, event: str = "payment.succeeded") -> None:
        order_ref = self.provider.references[payment_id]
        body = {"event": event, "object": {"id": payment_id, "metadata": {"order_ref": order_ref}}}
        await self.webhook.system(
            HandleWebhookDto(
                gateway_type=PaymentGatewayType.YOOKASSA,
                request=WebhookRequest(
                    body=json.dumps(body).encode(), headers={}, client_ip="77.75.153.10"
                ),
            )
        )

    def of_type(self, event_class: type) -> list[Any]:
        return [event for event in self.events.events if isinstance(event, event_class)]


@pytest.fixture
async def case(session, uow, user_id, plan_id, user_repository, transaction_repository, config):  # type: ignore[no-untyped-def]
    gateways = GatewayRepository(session)
    cards = SavedMethodRepository(session)
    provider, dispatch, events = FakeYooKassa(), RecordingDispatch(), RecordingEventPublisher()
    async with uow:
        await gateways.update_settings(
            PaymentGatewayType.YOOKASSA,
            {
                "shop_id": "1000",
                "api_key": "k",
                "payment_mode": "both",
                "one_tap_enabled": "true",
            },
        )
        await gateways.set_active(PaymentGatewayType.YOOKASSA, True)
        card = await save_card(session, user_id, one_tap=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as http:
        factory = PaymentGatewayFactory(config, PaymentHttpClient(http))
        charge = SavedMethodCharge(
            transaction_repository,
            cards,
            gateways,
            factory,
            user_repository,
            events,
            dispatch,
            FixedPaymentTexts(),
            uow,
        )
        yield ChargeCase(
            charge=charge,
            sweep=SettleSavedChargesUseCase(transaction_repository, charge, uow),
            webhook=HandlePaymentWebhookUseCase(
                transaction_repository,
                gateways,
                factory,
                user_repository,
                events,
                uow,
                dispatch,
                make_recurring_lifecycle(session),
                cards,
            ),
            provider=provider,
            dispatch=dispatch,
            events=events,
            cards=cards,
            card=card,
            transactions=transaction_repository,
            users=user_repository,
            uow=uow,
            user_id=user_id,
            plan_id=plan_id,
        )


async def test_paid_charge_is_settled_and_dispatched(case) -> None:
    order = await case.order()

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.PAID

    body = json.loads(case.provider.posts[0].content)
    assert body["payment_method_id"] == "method-token"
    assert "confirmation" not in body and "save_payment_method" not in body
    assert case.provider.posts[0].headers["Idempotence-Key"] == order.idempotency_key
    paid = await case.reload(order)
    assert (paid.status, paid.external_payment_id) == (TransactionStatus.PAID, "payment-1")
    assert paid.saved_method_id == case.card.id
    assert [m["idempotency_key"] for m in case.dispatch.messages] == [order.idempotency_key]
    # the same card, not another copy of it
    assert len(await case.cards.list_by_user(case.user_id)) == 1


async def test_the_receipt_keeps_the_vat_the_order_was_created_with(case) -> None:
    order = await case.order(customer_email="buyer@example.com", yookassa_receipt_vat_code=4)

    await case.charge.run(order.id, first_attempt=True)

    body = json.loads(case.provider.posts[0].content)
    assert body["receipt"]["items"][0]["vat_code"] == 4


async def test_post_answer_alone_does_not_settle(case) -> None:
    case.provider.status = "pending"
    order = await case.order()

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.PENDING

    assert await case.status(order) is TransactionStatus.PENDING
    assert case.dispatch.messages == []


async def test_decline_cancels_and_returns_discount(case) -> None:
    case.provider.status = "canceled"
    order = await case.order(discount_source=DiscountSource.PURCHASE, discount_percent=10)

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.DECLINED

    assert await case.status(order) is TransactionStatus.CANCELED
    assert (await case.users.find_by_id(case.user_id)).purchase_discount == 10
    # the customer is looking at the refusal already
    assert [event.answered for event in case.of_type(TransactionCanceledEvent)] == [True]


@pytest.mark.parametrize("code", [400, 401, 403, 404])
async def test_first_request_refused_fails_the_order(case, code) -> None:
    case.provider.reject, case.provider.reject_code = True, code
    order = await case.order(discount_source=DiscountSource.PURCHASE, discount_percent=10)

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.REFUSED

    assert await case.status(order) is TransactionStatus.FAILED
    assert (await case.users.find_by_id(case.user_id)).purchase_discount == 10


@pytest.mark.parametrize("code", [429, 500, 503])
async def test_an_unclear_answer_keeps_the_order_open(case, code) -> None:
    case.provider.reject, case.provider.reject_code = True, code
    order = await case.order()

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.PENDING
    assert await case.status(order) is TransactionStatus.PENDING


async def test_lost_response_settles_once_with_the_same_key(case) -> None:
    case.provider.lose_response = True
    order = await case.order()
    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.PENDING
    await case.age(order, timedelta(minutes=2))

    await case.sweep.system()
    await case.sweep.system()

    assert await case.status(order) is TransactionStatus.PAID
    assert len(case.provider.posts) == 2 and len(case.provider.keys) == 1
    assert case.provider.posts[0].content == case.provider.posts[1].content
    assert len(case.dispatch.messages) == 1


async def test_a_fresh_charge_is_left_to_the_request_that_sent_it(case) -> None:
    await case.order()

    await case.sweep.system()

    assert case.provider.requests == []


async def test_4xx_on_a_resend_keeps_the_order_open(case) -> None:
    case.provider.reject = True
    order = await case.order()

    assert await case.charge.run(order.id, first_attempt=False) is SavedChargeOutcome.PENDING
    assert await case.status(order) is TransactionStatus.PENDING


async def test_nothing_is_sent_after_ten_minutes(case) -> None:
    order = await case.order()
    await case.age(order, timedelta(minutes=11))

    await case.sweep.system()

    assert case.provider.requests == []
    assert await case.status(order) is TransactionStatus.PENDING


@pytest.mark.parametrize("known", [False, True])
async def test_unknown_outcome_alerts_an_admin_once(case, known) -> None:
    case.provider.status = "pending"
    order = await case.order(discount_source=DiscountSource.PURCHASE, discount_percent=10)
    if known:
        await case.charge.run(order.id, first_attempt=True)
        await case.age(order, timedelta(hours=23))
        await case.sweep.system()
        assert await case.status(order) is TransactionStatus.PENDING
    await case.age(order, timedelta(hours=24) if known else timedelta(minutes=30))

    await case.sweep.system()
    await case.sweep.system()

    assert await case.status(order) is TransactionStatus.FAILED
    [event] = case.of_type(SavedChargeUnknownEvent)
    assert (event.order_id, event.user_id, event.amount) == (
        order.id,
        case.user_id,
        "500.00",
    )
    assert (await case.users.find_by_id(case.user_id)).purchase_discount == 10


async def test_late_webhook_still_settles_an_unknown_charge(case) -> None:
    case.provider.lose_response = True
    order = await case.order()
    await case.charge.run(order.id, first_attempt=True)
    await case.age(order, timedelta(minutes=31))
    await case.sweep.system()
    assert await case.status(order) is TransactionStatus.FAILED

    await case.notify("payment-1")

    assert await case.status(order) is TransactionStatus.PAID
    assert len(case.dispatch.messages) == 1


async def test_card_removed_in_flight_is_only_polled(case) -> None:
    case.provider.status = "pending"
    order = await case.order()
    await case.charge.run(order.id, first_attempt=True)
    async with case.uow:
        await case.cards.delete_all_by_user(case.user_id)
    await case.age(order, timedelta(minutes=2))
    case.provider.status = "succeeded"

    await case.sweep.system()

    assert await case.status(order) is TransactionStatus.PAID
    assert len(case.provider.posts) == 1


async def test_a_removed_card_is_never_sent(case) -> None:
    order = await case.order()
    async with case.uow:
        await case.cards.delete_all_by_user(case.user_id)

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.UNAVAILABLE

    assert case.provider.requests == []
    assert await case.status(order) is TransactionStatus.FAILED


async def test_a_shop_gone_before_the_charge_is_refused_at_once(case) -> None:
    order = await case.order()
    async with case.uow:
        await GatewayRepository(case.transactions.session).update_settings(
            PaymentGatewayType.YOOKASSA, {"shop_id": "2000"}
        )

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.UNAVAILABLE

    assert case.provider.requests == []
    assert await case.status(order) is TransactionStatus.FAILED
    assert case.of_type(SavedChargeUnknownEvent) == []


async def test_webhook_during_the_charge_settles_once(case) -> None:
    order = await case.order()
    case.provider.on_post = case.notify

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.PAID

    assert await case.status(order) is TransactionStatus.PAID
    assert len(case.dispatch.messages) == 1


@pytest.mark.parametrize(
    ("reason", "offered"),
    [
        ("permission_revoked", False),
        ("card_expired", False),
        ("payment_method_restricted", False),
        ("insufficient_funds", True),
    ],
)
@pytest.mark.parametrize("by_webhook", [False, True])
async def test_a_card_that_can_no_longer_pay_is_not_offered(
    case, reason, offered, by_webhook
) -> None:
    case.provider.cancellation_reason = reason
    order = await case.order()
    if by_webhook:
        case.provider.status = "pending"
        await case.charge.run(order.id, first_attempt=True)
        case.provider.status = "canceled"
        await case.notify("payment-1", "payment.canceled")
    else:
        case.provider.status = "canceled"
        await case.charge.run(order.id, first_attempt=True)

    assert await case.status(order) is TransactionStatus.CANCELED
    assert (await case.cards.find(case.card.id)).one_tap is offered


async def test_a_cancel_webhook_recovers_a_lost_payment_id(case) -> None:
    case.provider.lose_response = True
    order = await case.order()
    await case.charge.run(order.id, first_attempt=True)
    case.provider.status = "canceled"

    await case.notify("payment-1", "payment.canceled")

    assert (await case.reload(order)).external_payment_id == "payment-1"


@pytest.mark.parametrize("field", ["amount", "reference"])
async def test_a_payment_for_something_else_changes_nothing(case, field) -> None:
    order = await case.order(**({"final_price": Decimal("499")} if field == "amount" else {}))
    if field == "reference":

        async def swap(payment_id: str) -> None:
            case.provider.references[payment_id] = "another-order"

        case.provider.on_post = swap

    assert await case.charge.run(order.id, first_attempt=True) is SavedChargeOutcome.PENDING
    assert case.dispatch.messages == []


async def test_one_broken_order_does_not_stop_the_rest(case, monkeypatch) -> None:
    first, second = await case.order(), await case.order()
    for order in (first, second):
        await case.age(order, timedelta(minutes=2))
    run = case.charge.run

    async def failing(order_id: int, *, first_attempt: bool) -> Optional[SavedChargeOutcome]:
        if order_id == first.id:
            raise RuntimeError("broken")
        return await run(order_id, first_attempt=first_attempt)

    monkeypatch.setattr(case.charge, "run", failing)

    await case.sweep.system()

    assert await case.status(first) is TransactionStatus.PENDING
    assert await case.status(second) is TransactionStatus.PAID


async def test_expiry_sweep_skips_saved_charges(case) -> None:
    past = datetime_now() - timedelta(minutes=1)
    saved = await case.order(expires_at=past)
    async with case.uow:
        listed = await case.transactions.list_expired_pending(datetime_now())
    assert saved.id not in [order.id for order in listed]


async def test_an_open_charge_is_seen_until_it_ends(case) -> None:
    order = await case.order()
    assert await case.transactions.has_open_saved_charge(case.user_id)

    await case.charge.run(order.id, first_attempt=True)

    assert not await case.transactions.has_open_saved_charge(case.user_id)

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any, Optional
from uuid import uuid4

import httpx
import pytest
from dishka import AsyncContainer, Provider, Scope, provide
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import AppConfig
from app.core.db.models import (
    CurrencyRate,
    PaymentGateway,
    Plan,
    PricingSettings,
    RecurringPayment,
    Transaction,
    User,
)
from app.core.db.uow import UnitOfWork
from app.core.enums import (
    Currency,
    PaymentGatewayType,
    PaymentMethodKind,
    PlanType,
    PurchaseChannel,
    PurchaseType,
    SubscriptionStatus,
    TransactionStatus,
)
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    AppError,
    ConflictError,
    PaymentGatewayError,
    ValidationError,
)
from app.core.ports import EventPublisher
from app.core.utils.time import datetime_now
from app.modules.gateways.repository import GatewayRepository
from app.modules.plans.dto import (
    CreatePlanDto,
    PlanDto,
    PlanSquadsDto,
    SetPlanDurationDto,
    UpdatePlanDto,
)
from app.modules.plans.repository import PlanRepository
from app.modules.recurring_payments.repository import RecurringPaymentRepository
from app.modules.recurring_payments.usecases import GetCheckoutRecurringTermsUseCase
from app.modules.saved_methods import SavedMethodRepository
from app.modules.subscriptions import PurchaseSubscriptionDispatch
from app.modules.subscriptions.dto import CreateSubscriptionDto, PlanSnapshot
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.transactions.dto import CheckoutResultDto, CreateCheckoutDto, TransactionDto
from app.modules.transactions.gateways.base import PaymentHttpClient
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.usecases import CreateCheckoutUseCase
from app.modules.users import UserDto
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository
from tests.fakes.container import make_test_container
from tests.fakes.dispatch import RecordingDispatch
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.recurring import fulfil
from tests.modules.recurring_payments.harness import FakeYooKassa
from tests.modules.saved_methods.factories import save_card
from tests.modules.transactions.test_repository import _order_dto

_SETTINGS = {
    "shop_id": "1000",
    "api_key": "k",
    "payment_mode": "both",
    "one_tap_enabled": "true",
}


class _FakesProvider(Provider):
    scope = Scope.APP

    def __init__(self, provider: FakeYooKassa, dispatch: RecordingDispatch) -> None:
        super().__init__()
        self._provider = provider
        self._dispatch = dispatch

    @provide
    def payment_http(self) -> PaymentHttpClient:
        transport = httpx.MockTransport(self._provider)
        return PaymentHttpClient(httpx.AsyncClient(transport=transport))

    @provide
    def events(self) -> EventPublisher:
        return RecordingEventPublisher()

    @provide
    def purchase_dispatch(self) -> PurchaseSubscriptionDispatch:
        return self._dispatch


async def _checkout(
    container: AsyncContainer, buyer: UserDto, data: CreateCheckoutDto
) -> CheckoutResultDto:
    async with container() as scope:
        return await (await scope.get(CreateCheckoutUseCase))(buyer, data)


async def _sell_plan(plans: PlanRepository, code: str, price: str = "500.00") -> PlanDto:
    plan = await plans.create(
        CreatePlanDto(
            public_code=code, name=code, type=PlanType.BOTH, traffic_limit=100, device_limit=3
        )
    )
    await plans.set_durations(
        plan.id, [SetPlanDurationDto(days=30, order_index=0, base_price=Decimal(price))]
    )
    await plans.update_squads(
        plan.id, PlanSquadsDto(internal_squads=[uuid4()], external_squad=None)
    )
    return await plans.update(UpdatePlanDto(plan_id=plan.id, is_active=True))


async def _open_shop(gateways: GatewayRepository, **extra: str) -> None:
    await gateways.update_settings(PaymentGatewayType.YOOKASSA, {**_SETTINGS, **extra})
    await gateways.set_active(PaymentGatewayType.YOOKASSA, True)


def _order_for(plan: PlanDto, card_id: int, **overrides: Any) -> CreateCheckoutDto:
    return replace(
        CreateCheckoutDto(
            channel=PurchaseChannel.CABINET,
            in_telegram=False,
            plan_id=plan.id,
            duration_days=30,
            currency=Currency.RUB,
            purchase_type=PurchaseType.NEW,
            gateway_type=None,
            expected_price=Decimal("500.00"),
            saved_method_id=card_id,
        ),
        **overrides,
    )


class Shop:
    def __init__(
        self,
        session: AsyncSession,
        container: AsyncContainer,
        provider: FakeYooKassa,
        dispatch: RecordingDispatch,
    ) -> None:
        self.session = session
        self.container = container
        self.provider = provider
        self.dispatch = dispatch
        self.gateways = GatewayRepository(session)
        self.transactions = TransactionRepository(session)
        self.recurring = RecurringPaymentRepository(session)
        self.cards = SavedMethodRepository(session)
        self.buyer: UserDto
        self.plan: PlanDto
        self.card_id = 0

    def data(self, **overrides: Any) -> CreateCheckoutDto:
        return _order_for(self.plan, self.card_id, **overrides)

    async def buy(self, data: Optional[CreateCheckoutDto] = None) -> CheckoutResultDto:
        return await _checkout(self.container, self.buyer, data or self.data())

    async def order(self, order_id: int) -> TransactionDto:
        return await self.transactions.get_by_id_for_update(order_id)

    async def orders(self) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.user_id == self.buyer.id)
        )
        return int(count or 0)

    async def subscribe(self, plan: PlanDto) -> int:
        created = await SubscriptionRepository(self.session).create(
            CreateSubscriptionDto(
                user_id=self.buyer.id,
                remnawave_user_id=943_001,
                status=SubscriptionStatus.ACTIVE,
                traffic_limit=100,
                device_limit=3,
                expire_at=datetime_now() + timedelta(days=3),
                url="https://example.com/saved",
                plan_snapshot=PlanSnapshot.from_plan(
                    plan, price_paid=Decimal("500"), currency=Currency.RUB, duration_days=30
                ),
            )
        )
        return created.id

    async def with_consent(self, data: CreateCheckoutDto) -> CreateCheckoutDto:
        async with self.container() as scope:
            terms = await (await scope.get(GetCheckoutRecurringTermsUseCase))(
                self.buyer, replace(data, gateway_type=PaymentGatewayType.YOOKASSA)
            )
        assert terms.terms is not None
        return replace(data, recurring_consent=True, recurring_terms_id=terms.terms.terms_id)


@pytest.fixture
async def shop(session: AsyncSession, config: AppConfig) -> AsyncIterator[Shop]:
    provider, dispatch = FakeYooKassa(), RecordingDispatch()
    container = make_test_container(session, config, _FakesProvider(provider, dispatch))
    shop = Shop(session, container, provider, dispatch)
    shop.buyer = await UserRepository(session).create(
        CreateUserDto(name="card buyer", telegram_id=943_001)
    )
    shop.plan = await _sell_plan(PlanRepository(session), "saved-card-plan")
    await _open_shop(shop.gateways)
    shop.card_id = (await save_card(session, shop.buyer.id, one_tap=True)).id
    yield shop
    await container.close()


async def _refused(shop: Shop, data: Optional[CreateCheckoutDto] = None) -> AppError:
    with pytest.raises(AppError) as raised:
        await shop.buy(data)
    return raised.value


async def test_a_new_subscription_is_paid_with_the_card(shop) -> None:
    result = await shop.buy()

    assert result.confirmation_url is None
    order = await shop.order(result.order_id)
    assert (order.status, order.purchase_type) == (TransactionStatus.PAID, PurchaseType.NEW)
    assert (order.gateway_type, order.gateway_account) == (PaymentGatewayType.YOOKASSA, "1000")
    assert order.saved_method_id == shop.card_id and order.saved_charge_at is not None
    assert [m["idempotency_key"] for m in shop.dispatch.messages] == [order.idempotency_key]


async def test_a_renewal_is_paid_with_the_card(shop) -> None:
    subscription_id = await shop.subscribe(shop.plan)

    result = await shop.buy(
        shop.data(purchase_type=PurchaseType.RENEW, target_subscription_id=subscription_id)
    )

    order = await shop.order(result.order_id)
    assert order.status is TransactionStatus.PAID
    assert shop.dispatch.messages[0]["purchase_type"] == "RENEW"
    assert shop.dispatch.messages[0]["target_subscription_id"] == subscription_id


async def test_a_plan_change_is_paid_with_the_card(shop) -> None:
    subscription_id = await shop.subscribe(shop.plan)
    other = await _sell_plan(PlanRepository(shop.session), "saved-card-other")

    result = await shop.buy(
        shop.data(
            plan_id=other.id,
            purchase_type=PurchaseType.CHANGE,
            target_subscription_id=subscription_id,
        )
    )

    assert (await shop.order(result.order_id)).status is TransactionStatus.PAID
    assert shop.dispatch.messages[0]["purchase_type"] == "CHANGE"


@pytest.mark.parametrize(
    ("shown", "code"),
    [(None, ErrorCode.SAVED_METHOD_PRICE_REQUIRED), (Decimal("499.00"), ErrorCode.PRICE_CHANGED)],
)
async def test_missing_or_stale_price_is_refused(shop, shown, code) -> None:
    error = await _refused(shop, shop.data(expected_price=shown))

    assert error.code is code
    assert shop.provider.requests == [] and await shop.orders() == 0


async def test_client_cannot_pick_the_markup_row(shop) -> None:
    await _open_shop(shop.gateways, payment_methods="BANK_CARD,SBP")
    await shop.gateways.set_markup(
        PaymentGatewayType.YOOKASSA, PaymentMethodKind.BANK_CARD, Decimal("10")
    )
    shop.provider.amount = "550.00"

    cheaper = await _refused(shop, shop.data(payment_method=PaymentMethodKind.SBP))
    result = await shop.buy(
        shop.data(payment_method=PaymentMethodKind.SBP, expected_price=Decimal("550.00"))
    )

    assert cheaper.code is ErrorCode.PRICE_CHANGED
    order = await shop.order(result.order_id)
    assert order.final_price == Decimal("550.00")
    assert order.payment_method is PaymentMethodKind.BANK_CARD


async def test_a_card_removed_while_the_order_is_made_charges_nothing(shop, monkeypatch) -> None:
    replaced = CreateCheckoutUseCase._cancel_replaced

    async def removed_meanwhile(self: CreateCheckoutUseCase, *args: Any) -> Optional[int]:
        await shop.cards.delete([shop.card_id])
        return await replaced(self, *args)

    monkeypatch.setattr(CreateCheckoutUseCase, "_cancel_replaced", removed_meanwhile)

    error = await _refused(shop)

    assert error.code is ErrorCode.SAVED_METHOD_NOT_AVAILABLE
    assert shop.provider.requests == [] and await shop.orders() == 0


async def test_another_customers_card_charges_nothing(shop) -> None:
    other = await UserRepository(shop.session).create(
        CreateUserDto(name="other", telegram_id=943_002)
    )
    theirs = await save_card(shop.session, other.id, one_tap=True)

    error = await _refused(shop, shop.data(saved_method_id=theirs.id))

    assert isinstance(error, ValidationError)
    assert error.code is ErrorCode.SAVED_METHOD_NOT_AVAILABLE
    assert shop.provider.requests == []


async def test_second_charge_is_refused_while_one_is_open(shop) -> None:
    shop.provider.status = "pending"
    first = await shop.buy()

    error = await _refused(shop)

    assert isinstance(error, ConflictError)
    assert error.code is ErrorCode.SAVED_CHARGE_IN_PROGRESS
    assert len(shop.provider.posts) == 1 and await shop.orders() == 1
    assert (await shop.order(first.order_id)).status is TransactionStatus.PENDING


async def test_open_charge_cannot_be_replaced(shop) -> None:
    shop.provider.status = "pending"
    first = await shop.buy()

    error = await _refused(
        shop,
        shop.data(
            saved_method_id=None,
            gateway_type=PaymentGatewayType.YOOKASSA,
            replaces_order_id=first.order_id,
        ),
    )

    assert error.code is ErrorCode.SAVED_CHARGE_IN_PROGRESS
    assert (await shop.order(first.order_id)).status is TransactionStatus.PENDING
    assert await shop.orders() == 1


async def test_an_open_charge_outlives_the_usual_order(shop) -> None:
    shop.provider.status = "pending"
    subscription_id = await shop.subscribe(shop.plan)

    await shop.buy(
        shop.data(purchase_type=PurchaseType.RENEW, target_subscription_id=subscription_id)
    )

    # auto-renewal holds back for as long as the charge may still go through
    later = datetime_now() + timedelta(hours=23)
    assert await shop.transactions.has_open_manual_order(subscription_id, later)


async def test_paying_with_the_card_alone_starts_no_auto_renewal(shop) -> None:
    subscription_id = await shop.subscribe(shop.plan)
    result = await shop.buy()

    await fulfil(shop.session, result.order_id, subscription_id)

    assert await shop.recurring.get(subscription_id) is None


async def test_auto_renewal_with_its_own_consent_renews_from_the_same_card(shop) -> None:
    subscription_id = await shop.subscribe(shop.plan)
    result = await shop.buy(await shop.with_consent(shop.data()))

    await fulfil(shop.session, result.order_id, subscription_id)

    mandate = await shop.recurring.get(subscription_id)
    assert mandate is not None and mandate.enabled
    assert (mandate.saved_method_id, mandate.shop_id) == (shop.card_id, "1000")
    assert len(await shop.cards.list_by_user(shop.buyer.id)) == 1


async def test_recurring_only_mode_still_requires_consent(shop) -> None:
    await _open_shop(shop.gateways, payment_mode="recurring")

    error = await _refused(shop)

    assert error.code is ErrorCode.RECURRING_CONSENT_REQUIRED
    assert shop.provider.requests == []


async def test_running_auto_renewal_blocks_the_charge(shop) -> None:
    subscription_id = await shop.subscribe(shop.plan)
    running = await shop.transactions.create(
        replace(_recurring_order(shop, subscription_id), idempotency_key=uuid4().hex)
    )
    shop.session.add(
        RecurringPayment(
            subscription_id=subscription_id,
            enabled=True,
            shop_id="1000",
            saved_method_id=shop.card_id,
            pending_transaction_id=running.id,
            submitted_at=datetime_now(),
            next_attempt_at=datetime_now(),
        )
    )
    await shop.session.flush()

    error = await _refused(
        shop,
        shop.data(purchase_type=PurchaseType.RENEW, target_subscription_id=subscription_id),
    )

    assert error.code is ErrorCode.RECURRING_PAYMENT_IN_PROGRESS
    assert shop.provider.requests == []


def _recurring_order(shop: Shop, subscription_id: int) -> Any:
    return replace(
        _order_dto(user_id=shop.buyer.id, plan_id=shop.plan.id, idempotency_key="running"),
        purchase_type=PurchaseType.RENEW,
        target_subscription_id=subscription_id,
        is_recurring=True,
    )


async def test_free_order_charges_nothing(shop) -> None:
    free = await _sell_plan(PlanRepository(shop.session), "saved-card-free", price="0")

    result = await shop.buy(shop.data(plan_id=free.id, expected_price=Decimal("0")))

    order = await shop.order(result.order_id)
    assert order.status is TransactionStatus.PAID
    assert order.saved_charge_at is None and order.saved_method_id is None
    assert shop.provider.requests == []


async def test_a_bank_refusal_is_told_at_once(shop) -> None:
    shop.provider.status = "canceled"

    error = await _refused(shop)

    assert isinstance(error, ConflictError) and error.code is ErrorCode.SAVED_METHOD_DECLINED
    # the next try is a new order, not a blocked one
    shop.provider.status = "succeeded"
    assert (await shop.buy()).confirmation_url is None


async def test_a_yookassa_refusal_is_a_gateway_error(shop) -> None:
    shop.provider.reject = True

    error = await _refused(shop)

    assert isinstance(error, PaymentGatewayError)


async def test_an_unanswered_charge_leaves_the_order_waiting(shop) -> None:
    shop.provider.lose_response = True

    result = await shop.buy()

    assert result.confirmation_url is None
    assert (await shop.order(result.order_id)).status is TransactionStatus.PENDING


async def test_the_order_remembers_the_receipt_vat(shop) -> None:
    await _open_shop(shop.gateways, vat_code="4")

    result = await shop.buy(shop.data(customer_email="buyer@example.com"))

    assert (await shop.order(result.order_id)).yookassa_receipt_vat_code == 4
    body = json.loads(shop.provider.posts[0].content)
    assert body["receipt"]["items"][0]["vat_code"] == 4


async def test_two_taps_at_once_charge_one_time(engine: AsyncEngine, config: AppConfig) -> None:
    # separate connections: the per-user lock serializes nothing inside one session
    provider, dispatch = FakeYooKassa(), RecordingDispatch()
    provider.status = "pending"
    codes: list[str] = []
    # what the checkouts commit besides the buyer: a table empty before is emptied again
    shared = (PaymentGateway, CurrencyRate, PricingSettings)
    async with engine.connect() as connection:
        for model in shared:
            assert not await connection.scalar(select(func.count()).select_from(model))
    try:
        async with AsyncSession(engine, expire_on_commit=False) as setup, UnitOfWork(setup):
            buyer = await UserRepository(setup).create(
                CreateUserDto(name="two taps", telegram_id=943_900)
            )
            plan = await _sell_plan(PlanRepository(setup), "saved-card-race")
            await _open_shop(GatewayRepository(setup))
            card = await save_card(setup, buyer.id, one_tap=True)

        async def tap() -> None:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                container = make_test_container(session, config, _FakesProvider(provider, dispatch))
                try:
                    await _checkout(container, buyer, _order_for(plan, card.id))
                    codes.append("ok")
                except ConflictError as error:
                    codes.append(error.code.value)
                finally:
                    await container.close()

        await asyncio.gather(tap(), tap(), tap())
        assert sorted(codes) == ["SAVED_CHARGE_IN_PROGRESS"] * 2 + ["ok"]
        assert len(provider.posts) == 1
    finally:
        async with engine.begin() as cleanup:
            buyers = select(User.id).where(User.telegram_id == 943_900)
            await cleanup.execute(delete(Transaction).where(Transaction.user_id.in_(buyers)))
            await cleanup.execute(delete(Plan).where(Plan.public_code == "saved-card-race"))
            await cleanup.execute(delete(User).where(User.telegram_id == 943_900))
            for model in shared:
                await cleanup.execute(delete(model))

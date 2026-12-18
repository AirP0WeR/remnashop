from decimal import Decimal
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram_dialog import StartMode

from app.core.constants import USER_KEY
from app.core.enums import Currency, DiscountSource, Locale, PaymentGatewayType, PaymentMethodKind
from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError, ConflictError, ValidationError
from app.modules.subscriptions import PlanCatalogDto
from app.modules.transactions import PaymentMethodDto, SavedMethodOfferDto
from app.modules.transactions.dto import CheckoutResultDto
from app.telegram.routers.purchase.getters import confirm_getter, method_getter
from app.telegram.routers.purchase.handlers import (
    checkout_data,
    on_confirm,
    on_duration_selected,
    on_method_selected,
    select_duration,
)
from app.telegram.states import MainMenu, Purchase
from tests.seeded_translations import seeded_hub
from tests.telegram.routers.purchase.test_handlers import (
    _RUB_METHOD,
    _STARS_METHOD,
    _i18n,
    _manager,
    _plan,
    _quote,
)

_CATALOG = PlanCatalogDto(plans=[_plan(id=10)], anchor_currency=Currency.RUB)


def _card(
    id: int = 5,
    *,
    kind: Optional[PaymentMethodKind] = PaymentMethodKind.BANK_CARD,
    last4: Optional[str] = "4444",
    requires_email: bool = False,
) -> SavedMethodOfferDto:
    return SavedMethodOfferDto(
        saved_method_id=id,
        gateway_type=PaymentGatewayType.YOOKASSA,
        currency=Currency.RUB,
        kind=kind,
        last4=last4,
        expiry_month=8,
        expiry_year=2028,
        payment_method=None,
        requires_email=requires_email,
        asks_email=requires_email,
        recurring_available=False,
        recurring_required=False,
    )


async def _selected(
    cards: list[SavedMethodOfferDto], methods: Optional[list[PaymentMethodDto]] = None
) -> AsyncMock:
    manager = _manager(dialog_data={"plan_id": 10, "purchase_type": "NEW"})
    offered = [_RUB_METHOD] if methods is None else methods
    quote = _quote()
    quote.return_value.configure_mock(
        discount_percent=0, discount_source=DiscountSource.NONE, change_credit_days=0
    )
    assert await select_duration(manager, _CATALOG, 30, offered, quote, cards) is None
    return manager


async def _pick(manager: AsyncMock, row_id: str) -> None:
    manager.item_id = row_id
    await on_method_selected(MagicMock(), MagicMock(), manager)


async def _paid_with_card(
    *, result: Optional[CheckoutResultDto] = None, error: Optional[AppError] = None
) -> tuple[AsyncMock, MagicMock]:
    manager = await _selected([_card()])
    await _pick(manager, "card.5")
    manager.switch_to.reset_mock()
    callback = MagicMock(answer=AsyncMock())
    await on_confirm.__dishka_orig_func__(
        callback,
        MagicMock(),
        manager,
        create_checkout=AsyncMock(return_value=result, side_effect=error),
        join_payment_waitlist=AsyncMock(),
        i18n=_i18n(),
    )
    return manager, callback


async def test_cards_come_before_the_other_methods() -> None:
    manager = await _selected([_card(5), _card(6, last4="5555")], [_RUB_METHOD, _STARS_METHOD])

    assert [m["id"] for m in manager.dialog_data["methods"]] == [
        "card.5",
        "card.6",
        "YOOKASSA",
        "TELEGRAM_STARS",
    ]


async def test_one_method_and_one_card_still_open_the_choice() -> None:
    manager = await _selected([_card()])

    manager.switch_to.assert_awaited_once_with(Purchase.METHOD)


async def test_the_picked_card_reaches_the_checkout() -> None:
    manager = await _selected([_card()])

    await _pick(manager, "card.5")

    data = checkout_data(manager)
    assert data.saved_method_id == 5
    assert data.gateway_type is PaymentGatewayType.YOOKASSA
    assert data.expected_price == Decimal("199")


async def test_another_method_forgets_the_card() -> None:
    manager = await _selected([_card()])
    await _pick(manager, "card.5")

    await _pick(manager, "YOOKASSA")

    assert checkout_data(manager).saved_method_id is None


async def test_another_duration_forgets_the_card() -> None:
    manager = await _selected([_card()])
    await _pick(manager, "card.5")

    # the card was removed meanwhile: the only method left is picked by itself
    await select_duration(manager, _CATALOG, 30, [_RUB_METHOD], _quote(), [])

    assert checkout_data(manager).saved_method_id is None


async def test_a_card_that_needs_a_receipt_asks_for_the_email() -> None:
    manager = await _selected([_card(requires_email=True)])
    manager.middleware_data[USER_KEY].email = None

    await _pick(manager, "card.5")

    manager.switch_to.assert_awaited_with(Purchase.EMAIL)


async def test_the_duration_step_offers_the_customers_cards() -> None:
    manager = _manager(dialog_data={"plan_id": 10, "purchase_type": "NEW"})
    manager.item_id = "30"

    await on_duration_selected.__dishka_orig_func__(
        MagicMock(),
        MagicMock(),
        manager,
        list_active_plans=AsyncMock(return_value=_CATALOG),
        list_payment_methods=AsyncMock(return_value=[_RUB_METHOD]),
        list_saved_methods=AsyncMock(return_value=[_card()]),
        quote_checkout=_quote(),
        i18n=_i18n(),
    )

    assert manager.dialog_data["methods"][0]["id"] == "card.5"


async def test_a_sent_charge_is_confirmed_and_returns_to_the_menu() -> None:
    manager, callback = await _paid_with_card(result=CheckoutResultDto(order_id=1))

    callback.answer.assert_awaited_once_with("ntf-purchase.charge-sent")
    manager.start.assert_awaited_once_with(MainMenu.MAIN, mode=StartMode.RESET_STACK)


@pytest.mark.parametrize(
    ("error", "notice", "window"),
    [
        (
            ConflictError("x", code=ErrorCode.SAVED_METHOD_DECLINED),
            "ntf-purchase.card-declined",
            Purchase.METHOD,
        ),
        (
            ConflictError("x", code=ErrorCode.SAVED_CHARGE_IN_PROGRESS),
            "ntf-purchase.charge-in-progress",
            None,
        ),
        # a button drawn before the card was removed: the rows are stale, list them again
        (
            ValidationError("x", code=ErrorCode.SAVED_METHOD_NOT_AVAILABLE),
            "ntf-purchase.method-unavailable",
            Purchase.DURATION,
        ),
    ],
)
async def test_a_refused_charge_says_why(
    error: AppError, notice: str, window: Optional[object]
) -> None:
    manager, callback = await _paid_with_card(error=error)

    # a refusal about money stays twice as long
    callback.answer.assert_awaited_once_with(notice, important=True)
    if window is None:
        manager.switch_to.assert_not_awaited()
    else:
        manager.switch_to.assert_awaited_once_with(window)
    manager.start.assert_not_awaited()


async def _windows(card: SavedMethodOfferDto) -> tuple[str, dict[str, Any]]:
    """The card's row in the list of methods and the confirmation, in real texts."""
    manager = await _selected([card])
    manager.middleware_data[USER_KEY].language = Locale.RU
    hub = seeded_hub(Locale.RU)
    plans = AsyncMock(return_value=_CATALOG)
    methods = await method_getter.__dishka_orig_func__(manager, list_active_plans=plans, i18n=hub)
    await _pick(manager, f"card.{card.saved_method_id}")
    confirm = await confirm_getter.__dishka_orig_func__(
        manager,
        list_active_plans=plans,
        list_own_subscriptions=AsyncMock(return_value=[]),
        list_visible_legal_documents=MagicMock(execute=AsyncMock(return_value=[])),
        get_recurring_terms=AsyncMock(),
        bot=MagicMock(me=AsyncMock(return_value=MagicMock(username="shop_bot"))),
        i18n=hub,
    )
    return methods["methods"][0]["label"].text, confirm


async def test_the_card_is_set_apart_in_the_list_and_named_plainly_on_the_confirmation() -> None:
    row, confirm = await _windows(_card())

    # set apart from a new card in the list; beside the price, the cabinet's name
    assert row == "Сохранённая карта •• 4444 — 199 ₽"
    assert "<b>Способ оплаты</b>: Карта •• 4444" in confirm["window_text"]
    assert confirm["pay_text"].text.endswith("Оплатить 199\xa0₽")


async def test_a_method_without_digits_differs_from_its_ordinary_row() -> None:
    row, _ = await _windows(_card(kind=PaymentMethodKind.SBP, last4=None))

    assert row == "СБП (сохранено) — 199 ₽"


async def test_a_method_we_have_no_name_for_is_named_by_the_gateway() -> None:
    row, _ = await _windows(_card(kind=None, last4=None))

    assert "(сохранено)" in row

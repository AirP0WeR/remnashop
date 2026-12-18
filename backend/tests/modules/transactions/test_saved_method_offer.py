from datetime import timedelta

import pytest
from sqlalchemy import event, update

from app.core.db.models import Transaction
from app.core.enums import PaymentGatewayType, PaymentMethodKind
from app.core.exceptions import ValidationError
from app.core.utils.time import datetime_now
from app.modules.gateways.repository import GatewayRepository
from app.modules.saved_methods import SavedMethodRepository
from app.modules.settings.repository import SettingsRepository
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.saved_method_offer import SavedMethodOffers
from tests.modules.loyalty.factories import make_user, paid_order
from tests.modules.saved_methods.factories import save_card

_SETTINGS = {
    "shop_id": "1000",
    "api_key": "k",
    "payment_mode": "both",
    "one_tap_enabled": "true",
}


@pytest.fixture
def offers(session) -> SavedMethodOffers:
    return SavedMethodOffers(
        SavedMethodRepository(session),
        GatewayRepository(session),
        SettingsRepository(session),
        TransactionRepository(session),
    )


@pytest.fixture
async def buyer(user_repository) -> int:
    return await make_user(user_repository, 942_001)


async def _configure(gateway_repository, *, active: bool = True, **extra: str) -> None:
    await gateway_repository.update_settings(PaymentGatewayType.YOOKASSA, {**_SETTINGS, **extra})
    await gateway_repository.set_active(PaymentGatewayType.YOOKASSA, active)
    await gateway_repository.set_channels(
        PaymentGatewayType.YOOKASSA, telegram_enabled=True, cabinet_enabled=True
    )


async def test_a_card_the_customer_agreed_to_pay_with_is_offered(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository)
    card = await save_card(session, buyer, one_tap=True)

    offered = await offers.available(buyer, in_telegram=True)

    assert [offer.saved_method_id for offer in offered] == [card.id]
    assert (offered[0].kind, offered[0].last4) == (PaymentMethodKind.BANK_CARD, "4444")
    assert offered[0].payment_method is None
    assert offered[0].recurring_available and not offered[0].recurring_required


async def test_the_card_paid_with_last_comes_first(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository)
    used = await save_card(session, buyer, one_tap=True)
    newer = await save_card(session, buyer, one_tap=True, last4="5555")
    never = await save_card(session, buyer, one_tap=True, last4="6666")
    for method_id, days_ago in ((newer.id, 5), (used.id, 2), (newer.id, 9)):
        order_id = await paid_order(session, buyer, "100", days_ago=days_ago)
        await session.execute(
            update(Transaction).where(Transaction.id == order_id).values(saved_method_id=method_id)
        )

    offered = await offers.available(buyer, in_telegram=True)

    assert [offer.saved_method_id for offer in offered] == [used.id, newer.id, never.id]


@pytest.mark.parametrize(
    "extra",
    [
        {"one_tap_enabled": "false"},
        {"payment_mode": "single"},
        {"shop_id": "2000"},
        {"payment_methods": "SBP"},
        {"active": False},
    ],
    ids=["switched-off", "no-renewals", "other-shop", "kind-not-sold", "gateway-off"],
)
async def test_the_card_is_hidden(offers, buyer, gateway_repository, session, extra) -> None:
    await _configure(gateway_repository, **extra)
    card = await save_card(session, buyer, one_tap=True)

    assert await offers.available(buyer, in_telegram=True) == []
    with pytest.raises(ValidationError):
        await offers.require(buyer, card.id, in_telegram=True)


async def test_a_card_without_the_consent_is_hidden(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository)
    await save_card(session, buyer, one_tap=False)

    assert await offers.available(buyer, in_telegram=True) == []


async def test_an_expired_card_is_hidden(offers, buyer, gateway_repository, session) -> None:
    await _configure(gateway_repository)
    last_month = datetime_now().replace(day=1) - timedelta(days=1)
    await save_card(
        session,
        buyer,
        one_tap=True,
        expiry_month=last_month.month,
        expiry_year=last_month.year,
    )
    this_month = await save_card(
        session,
        buyer,
        one_tap=True,
        last4="1111",
        expiry_month=datetime_now().month,
        expiry_year=datetime_now().year,
    )

    assert [o.saved_method_id for o in await offers.available(buyer, in_telegram=True)] == [
        this_month.id
    ]


async def test_another_customers_card_is_refused(
    offers, buyer, gateway_repository, user_repository, session
) -> None:
    await _configure(gateway_repository)
    other = await make_user(user_repository, 942_002)
    theirs = await save_card(session, other, one_tap=True)

    with pytest.raises(ValidationError):
        await offers.require(buyer, theirs.id, in_telegram=True)


async def test_a_card_is_offered_only_in_the_channel_of_its_shop(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(
        gateway_repository,
        cabinet_shop_enabled="true",
        cabinet_shop_id="2000",
        cabinet_api_key="k2",
    )
    bot = await save_card(session, buyer, one_tap=True, shop_id="1000")
    cabinet = await save_card(session, buyer, one_tap=True, shop_id="2000", last4="5555")

    in_bot = await offers.available(buyer, in_telegram=True)
    in_cabinet = await offers.available(buyer, in_telegram=False)

    assert [offer.saved_method_id for offer in in_bot] == [bot.id]
    assert [offer.saved_method_id for offer in in_cabinet] == [cabinet.id]


@pytest.mark.parametrize(
    ("sold", "row"),
    [
        ("", None),
        ("BANK_CARD,ALL", PaymentMethodKind.BANK_CARD),
        ("SBP,ALL", None),
    ],
)
async def test_the_price_row_is_the_cards_kind_or_the_full_page(
    offers, buyer, gateway_repository, session, sold, row
) -> None:
    await _configure(gateway_repository, payment_methods=sold)
    await save_card(session, buyer, one_tap=True)

    assert [offer.payment_method for offer in await offers.available(buyer, in_telegram=True)] == [
        row
    ]


async def test_a_channel_the_shop_switched_off_offers_nothing(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository)
    await gateway_repository.set_channels(
        PaymentGatewayType.YOOKASSA, telegram_enabled=False, cabinet_enabled=True
    )
    await save_card(session, buyer, one_tap=True)

    assert await offers.available(buyer, in_telegram=True) == []
    assert len(await offers.available(buyer, in_telegram=False)) == 1


async def test_the_same_card_saved_twice_is_one_row(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository)
    await save_card(session, buyer, one_tap=True)
    newest = await save_card(session, buyer, one_tap=True)

    offered = await offers.available(buyer, in_telegram=True)

    assert [offer.saved_method_id for offer in offered] == [newest.id]


async def test_methods_without_a_number_are_never_merged(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository)
    for _ in range(2):
        await save_card(session, buyer, one_tap=True, kind=PaymentMethodKind.SBP, last4=None)

    assert len(await offers.available(buyer, in_telegram=True)) == 2


async def test_a_shop_that_issues_receipts_asks_for_an_email(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository, vat_code="1")
    await save_card(session, buyer, one_tap=True)

    [offer] = await offers.available(buyer, in_telegram=True)

    assert offer.requires_email and offer.asks_email


async def test_a_shop_without_one_tap_payments_reads_only_its_gateway(
    offers, buyer, gateway_repository, session
) -> None:
    await _configure(gateway_repository, one_tap_enabled="false")
    await save_card(session, buyer, one_tap=True)
    statements: list[str] = []

    def record(conn, cursor, statement, *args) -> None:
        statements.append(statement)

    engine = session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        assert await offers.available(buyer, in_telegram=False) == []
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert len(statements) == 1

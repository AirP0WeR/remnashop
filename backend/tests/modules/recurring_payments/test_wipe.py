from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import update

from app.core.db.models import RecurringPayment, Transaction
from app.core.enums import TransactionStatus
from app.core.utils.time import datetime_now
from app.modules.recurring_payments.usecases import WipeStalePaymentMethodsUseCase
from app.modules.saved_methods import SavedMethodRepository
from tests.modules.recurring_payments.harness import new_subscription
from tests.modules.saved_methods.factories import save_card

_OPTED_OUT: dict[str, Any] = {"enabled": False, "customer_disabled": True}


def _days_ago(days: int) -> Any:
    return datetime_now() - timedelta(days=days)


async def _set_mandate(session, uow, subscription_id: int, **values: Any) -> None:
    async with uow:
        await session.execute(
            update(RecurringPayment)
            .where(RecurringPayment.subscription_id == subscription_id)
            .values(**values)
        )


async def _wipe(case, session, uow) -> bool:
    """Whether the case's card is gone after the daily wipe."""
    cards = SavedMethodRepository(session)
    before = {card.id for card in await cards.list_by_user(case.user.id)}
    await WipeStalePaymentMethodsUseCase(case.repository, cards, uow).system()
    return not before & {card.id for card in await cards.list_by_user(case.user.id)}


@pytest.mark.parametrize(
    ("values", "wiped"),
    [
        ({**_OPTED_OUT, "disabled_at": 31}, True),
        ({**_OPTED_OUT, "disabled_at": 29}, False),
        # switched off by a refund, not by the customer
        ({"enabled": False, "disabled_at": 31, "last_error": "refunded"}, False),
        ({"enabled": True}, False),
    ],
)
async def test_only_the_customers_own_withdrawal_erases_the_card(
    case, session, uow, values, wiped
) -> None:
    if "disabled_at" in values:
        values = {**values, "disabled_at": _days_ago(values["disabled_at"])}
    await _set_mandate(session, uow, case.subscription.id, **values)

    assert await _wipe(case, session, uow) is wiped


async def test_a_payment_in_progress_keeps_the_card(case, session, uow) -> None:
    await _set_mandate(
        session,
        uow,
        case.subscription.id,
        **_OPTED_OUT,
        disabled_at=_days_ago(31),
        pending_transaction_id=case.source.id,
    )

    assert not await _wipe(case, session, uow)


@pytest.mark.parametrize(
    ("other", "wiped"),
    [
        ({**_OPTED_OUT, "disabled_at": 40}, True),
        ({**_OPTED_OUT, "disabled_at": 5}, False),
        ({"enabled": True}, False),
    ],
)
async def test_a_shared_card_waits_for_its_last_subscription(
    case, subscription_repository, session, uow, other, wiped
) -> None:
    await _set_mandate(session, uow, case.subscription.id, **_OPTED_OUT, disabled_at=_days_ago(31))
    mandate = await case.repository.get(case.subscription.id)
    second = await new_subscription(case, subscription_repository, uow, case.source.plan_snapshot)
    if "disabled_at" in other:
        other = {**other, "disabled_at": _days_ago(other["disabled_at"])}
    async with uow:
        session.add(
            RecurringPayment(
                subscription_id=second.id,
                saved_method_id=mandate.saved_method_id,
                next_attempt_at=datetime_now(),
                **other,
            )
        )

    assert await _wipe(case, session, uow) is wiped


@pytest.mark.parametrize(
    ("status", "fulfilled", "wiped"),
    [
        (TransactionStatus.PENDING, False, False),
        (TransactionStatus.PAID, False, False),
        (TransactionStatus.PAID, True, True),
        (TransactionStatus.CANCELED, False, True),
    ],
)
async def test_an_open_order_on_the_card_keeps_it(
    case, session, uow, status, fulfilled, wiped
) -> None:
    await _set_mandate(session, uow, case.subscription.id, **_OPTED_OUT, disabled_at=_days_ago(31))
    async with uow:
        await session.execute(
            update(Transaction)
            .where(Transaction.id == case.source.id)
            .values(status=status, fulfilled_at=datetime_now() if fulfilled else None)
        )

    assert await _wipe(case, session, uow) is wiped


@pytest.mark.parametrize("one_tap", [True, False])
async def test_a_card_no_subscription_uses_stays_only_for_one_tap(
    case, session, uow, one_tap
) -> None:
    async with uow:
        card = await save_card(session, case.user.id, one_tap=one_tap)

    await _wipe(case, session, uow)

    assert (await SavedMethodRepository(session).find(card.id) is not None) is one_tap

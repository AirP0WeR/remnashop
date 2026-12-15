from typing import Optional

from app.core.enums import TransactionStatus
from app.modules.saved_methods import SavedMethodRepository
from app.modules.transactions.gateways.base import ProviderPayment
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.saved_cards import remember_saved_card


async def remember_card(
    transactions: TransactionRepository, order_id: int, token: str, shop_id: str = "1000"
) -> None:
    """What settling the order does with the method YooKassa reports as saved."""
    order = await transactions.get_by_id(order_id)
    await remember_saved_card(
        order,
        ProviderPayment(
            paid=True,
            amount=order.final_price,
            currency=order.currency.value,
            reference=order.idempotency_key,
            status=TransactionStatus.PAID,
            saved_payment_method_id=token,
            payment_method_shop_id=shop_id,
        ),
        saved_methods=SavedMethodRepository(transactions.session),
        transactions=transactions,
    )


async def token_of(case) -> Optional[str]:  # type: ignore[no-untyped-def]
    """The provider token behind the case's mandate."""
    mandate = await case.repository.get(case.subscription.id)
    if mandate is None or mandate.saved_method_id is None:
        return None
    card = await SavedMethodRepository(case.repository.session).find(mandate.saved_method_id)
    return card.provider_method_id if card is not None else None

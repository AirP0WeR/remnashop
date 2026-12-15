from typing import Final, Optional

from app.core.enums import PaymentGatewayType
from app.modules.saved_methods import CreateSavedMethodDto, SavedMethodRepository
from app.modules.transactions.dto import TransactionDto
from app.modules.transactions.gateways.base import ProviderPayment
from app.modules.transactions.repository import TransactionRepository

# YooKassa's cancellation reasons after which this card can't pay again
_UNUSABLE_REASONS: Final[frozenset[str]] = frozenset(
    {"permission_revoked", "card_expired", "payment_method_restricted"}
)


async def withdraw_unusable_card(
    order: TransactionDto, reason: Optional[str], *, saved_methods: SavedMethodRepository
) -> None:
    if order.saved_method_id is not None and reason in _UNUSABLE_REASONS:
        await saved_methods.disallow_one_tap(order.saved_method_id)


async def remember_saved_card(
    order: TransactionDto,
    payment: ProviderPayment,
    *,
    saved_methods: SavedMethodRepository,
    transactions: TransactionRepository,
) -> None:
    """Saves the card the provider kept for a paid order the customer agreed to renew
    from. Inside the transaction that marked it paid, on the row it locked."""
    if order.saved_method_id is not None:
        # paid with a card that is already here: one moved from an older version has no label
        if payment.card is not None:
            await saved_methods.fill_label(order.saved_method_id, payment.card)
        return
    if (
        not payment.saved_payment_method_id
        or not payment.payment_method_shop_id
        or order.recurring_consent_id is None
        or order.is_recurring
        # charged to a card the customer removed since: it must not come back
        or order.saved_charge_at is not None
        or order.is_test
        or order.gateway_type is not PaymentGatewayType.YOOKASSA
    ):
        return
    card = await saved_methods.create_for_order(
        CreateSavedMethodDto(
            user_id=order.user_id,
            shop_id=payment.payment_method_shop_id,
            provider_method_id=payment.saved_payment_method_id,
            source_transaction_id=order.id,
            kind=payment.payment_method or order.payment_method,
            last4=payment.card.last4 if payment.card else None,
            expiry_month=payment.card.expiry_month if payment.card else None,
            expiry_year=payment.card.expiry_year if payment.card else None,
        )
    )
    await transactions.attach_saved_method(order.id, card.id)

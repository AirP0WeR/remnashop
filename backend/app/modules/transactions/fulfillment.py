from functools import partial
from typing import Optional

from app.core.db.uow import UnitOfWork
from app.core.enums import TransactionStatus
from app.core.ports import EventPublisher
from app.modules.saved_methods import SavedMethodRepository
from app.modules.subscriptions import PurchaseIdempotencyRepository, PurchaseSubscriptionDispatch
from app.modules.transactions.dto import TransactionDto
from app.modules.transactions.gateways.base import ProviderPayment
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.saved_cards import remember_saved_card
from app.modules.transactions.unpaid_orders import UNPAID_FINAL, clear_late_payment
from app.modules.users import UserRepository


async def settle_verified_payment(
    order: TransactionDto,
    payment: ProviderPayment,
    *,
    transaction_repository: TransactionRepository,
    user_repository: UserRepository,
    event_publisher: EventPublisher,
    uow: UnitOfWork,
    dispatch: PurchaseSubscriptionDispatch,
    saved_method_repository: SavedMethodRepository,
) -> bool:
    if order.status is TransactionStatus.PAID:
        return False
    async with uow:
        current = await transaction_repository.get_by_id_for_update(order.id)
        if current.status not in UNPAID_FINAL | {TransactionStatus.PENDING}:
            return False
        moved = await transaction_repository.mark_status_if(
            order.id,
            TransactionStatus.PAID,
            current=frozenset({current.status}),
            external_payment_id=payment.provider_payment_id or order.external_payment_id,
        )
        if not moved:
            return False
        await remember_saved_card(
            current,
            payment,
            saved_methods=saved_method_repository,
            transactions=transaction_repository,
        )
        if payment.payment_method is not None:
            await transaction_repository.fill_payment_method(order.id, payment.payment_method)
        if not current.is_test and await clear_late_payment(
            current,
            transaction_repository=transaction_repository,
            user_repository=user_repository,
            event_publisher=event_publisher,
        ):
            await uow.after_commit(partial(dispatch_fulfillment, dispatch, current))
    return True


async def dispatch_fulfillment(
    dispatch: PurchaseSubscriptionDispatch, order: TransactionDto
) -> None:
    # Keyed by the order's idempotency_key, so a redispatch of the same order
    # provisions it once.
    await dispatch.kiq(
        user_id=order.user_id,
        plan_snapshot=order.plan_snapshot.to_json(),
        duration_days=order.duration_days,
        price_paid=str(order.plan_paid),
        base_price=str(order.base_price),
        change_credit=str(order.change_credit),
        currency=order.currency.value,
        purchase_type=order.purchase_type.value,
        target_subscription_id=order.target_subscription_id,
        idempotency_key=order.idempotency_key,
        # an admin chose to issue it: a renewal of a since-changed plan goes on,
        # the sweep's redispatch included
        renew_other_plan=order.fulfillment_approved,
    )


async def link_fulfilled_order(
    transaction_repository: TransactionRepository,
    idempotency_repository: PurchaseIdempotencyRepository,
    order: TransactionDto,
    subscription_id: int,
) -> Optional[TransactionDto]:
    """Records a delivery the fulfilled task didn't, with the days a renewal pinned:
    a refund takes those back, not the nominal duration. The order it marked; None
    when it was already fulfilled."""
    marked = await transaction_repository.mark_fulfilled(order.id, subscription_id)
    added_days = await idempotency_repository.find_renew_added_days(order.idempotency_key)
    if added_days is not None:
        await transaction_repository.set_added_days(order.idempotency_key, added_days)
    return marked

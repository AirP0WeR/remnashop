from datetime import timedelta
from enum import StrEnum, auto
from typing import Final, Optional

import httpx
from loguru import logger

from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, PaymentGatewayType, TransactionStatus
from app.core.exceptions import PaymentGatewayError
from app.core.ports import EventPublisher
from app.core.utils.time import datetime_now
from app.modules.gateways import GatewayRepository
from app.modules.saved_methods import SavedMethodRepository
from app.modules.subscriptions import PurchaseSubscriptionDispatch
from app.modules.transactions.dto import PaymentTextDto, TransactionDto
from app.modules.transactions.events import SavedChargeUnknownEvent, TransactionCanceledEvent
from app.modules.transactions.fulfillment import settle_verified_payment
from app.modules.transactions.gateways.base import WebhookSignal
from app.modules.transactions.gateways.factory import PaymentGatewayFactory
from app.modules.transactions.gateways.yookassa import YooKassaGateway
from app.modules.transactions.ports import PaymentTexts
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.saved_cards import withdraw_unusable_card
from app.modules.transactions.unpaid_orders import give_back_purchase_discount
from app.modules.users import UserRepository

# past it the customer no longer expects a charge, so the request isn't repeated
_RESEND_WINDOW: Final[timedelta] = timedelta(minutes=10)
_UNANSWERED_TIMEOUT: Final[timedelta] = timedelta(minutes=30)
# how long a payment YooKassa knows of is polled, and the order's own lifetime
SAVED_CHARGE_TTL: Final[timedelta] = timedelta(hours=24)
# YooKassa turned the request down before any charge
_REFUSED_CODES: Final[frozenset[int]] = frozenset({400, 401, 403, 404})


class SavedChargeOutcome(StrEnum):
    PAID = auto()
    PENDING = auto()
    DECLINED = auto()
    REFUSED = auto()
    # nothing was sent: the card or its shop went away after the checkout
    UNAVAILABLE = auto()


_OUTCOMES: Final[dict[TransactionStatus, SavedChargeOutcome]] = {
    TransactionStatus.PENDING: SavedChargeOutcome.PENDING,
    TransactionStatus.PAID: SavedChargeOutcome.PAID,
    TransactionStatus.REFUNDED: SavedChargeOutcome.PAID,
    TransactionStatus.CANCELED: SavedChargeOutcome.DECLINED,
    TransactionStatus.FAILED: SavedChargeOutcome.REFUSED,
}


class SavedMethodCharge:
    """Charges an order to the customer's saved card and follows it to an outcome
    YooKassa confirmed. Safe to run again: the order's key makes it one payment."""

    def __init__(
        self,
        transaction_repository: TransactionRepository,
        saved_method_repository: SavedMethodRepository,
        gateway_repository: GatewayRepository,
        gateway_factory: PaymentGatewayFactory,
        user_repository: UserRepository,
        event_publisher: EventPublisher,
        purchase_dispatch: PurchaseSubscriptionDispatch,
        payment_texts: PaymentTexts,
        uow: UnitOfWork,
    ) -> None:
        self._transactions = transaction_repository
        self._saved_methods = saved_method_repository
        self._gateways = gateway_repository
        self._gateway_factory = gateway_factory
        self._users = user_repository
        self._event_publisher = event_publisher
        self._dispatch = purchase_dispatch
        self._payment_texts = payment_texts
        self._uow = uow

    async def run(self, order_id: int, *, first_attempt: bool) -> SavedChargeOutcome:
        async with self._uow:
            order = await self._transactions.get_by_id_for_update(order_id)
            if order.status is not TransactionStatus.PENDING:
                return _OUTCOMES[order.status]
            card = (
                await self._saved_methods.find(order.saved_method_id)
                if order.saved_method_id is not None
                else None
            )
            gateway = self._gateway_factory.build(
                PaymentGatewayType.YOOKASSA,
                await self._gateways.get_raw_settings(PaymentGatewayType.YOOKASSA),
            )
            if not isinstance(gateway, YooKassaGateway):
                raise PaymentGatewayError("Unexpected YooKassa gateway implementation")
            text = await self._payment_texts.describe(order, Locale.RU)

        if first_attempt and (card is None or not gateway.can_send(order.gateway_account)):
            await self._close(order, TransactionStatus.FAILED)
            return SavedChargeOutcome.UNAVAILABLE
        token = card.provider_method_id if card is not None else None
        await self._advance(order, gateway, text, token, first_attempt=first_attempt)
        async with self._uow:
            return _OUTCOMES[(await self._transactions.get_by_id_for_update(order_id)).status]

    async def _advance(
        self,
        order: TransactionDto,
        gateway: YooKassaGateway,
        text: PaymentTextDto,
        token: Optional[str],
        *,
        first_attempt: bool,
    ) -> None:
        assert order.saved_charge_at is not None
        age = datetime_now() - order.saved_charge_at
        payment_id = order.external_payment_id
        try:
            if payment_id is None and token is not None and (first_attempt or age < _RESEND_WINDOW):
                intent = await gateway.charge_saved_method(order, text, token)
                payment_id = intent.provider_payment_id
                async with self._uow:
                    await self._transactions.mark_status_if(
                        order.id,
                        TransactionStatus.PENDING,
                        current=frozenset({TransactionStatus.PENDING}),
                        external_payment_id=payment_id,
                    )
            if payment_id is not None and await self._poll(
                order.model_copy(update={"external_payment_id": payment_id}),
                gateway,
                answered=first_attempt,
            ):
                return
        except httpx.HTTPStatusError as error:
            code = error.response.status_code
            logger.warning(f"YooKassa answered HTTP {code} for saved-card order '{order.id}'")
            # a refused resend says nothing about the request before it
            if first_attempt and payment_id is None and code in _REFUSED_CODES:
                await self._close(order, TransactionStatus.FAILED)
                return
        except (httpx.HTTPError, PaymentGatewayError, ValueError) as error:
            logger.warning(
                f"Saved-card order '{order.id}' has no answer yet: {type(error).__name__}"
            )
        if age >= (_UNANSWERED_TIMEOUT if payment_id is None else SAVED_CHARGE_TTL):
            await self._give_up(order)

    async def _poll(
        self, order: TransactionDto, gateway: YooKassaGateway, *, answered: bool
    ) -> bool:
        """True once YooKassa named the outcome."""
        payment = await gateway.fetch_payment(
            order, WebhookSignal(reference=order.idempotency_key, claims_paid=True)
        )
        if gateway.payment_matches(order, payment):
            await settle_verified_payment(
                order,
                payment,
                transaction_repository=self._transactions,
                user_repository=self._users,
                event_publisher=self._event_publisher,
                uow=self._uow,
                dispatch=self._dispatch,
                saved_method_repository=self._saved_methods,
            )
            return True
        if (
            payment.status is TransactionStatus.CANCELED
            and payment.reference == order.idempotency_key
            and payment.amount == order.final_price
            and payment.currency == order.currency.value
        ):
            await self._close(
                order,
                TransactionStatus.CANCELED,
                reason=payment.cancellation_reason,
                answered=answered,
            )
            return True
        return False

    async def _close(
        self,
        order: TransactionDto,
        status: TransactionStatus,
        *,
        reason: Optional[str] = None,
        answered: bool = False,
    ) -> None:
        async with self._uow:
            if not await self._leave_pending(order, status):
                return
            if status is TransactionStatus.CANCELED:
                await withdraw_unusable_card(order, reason, saved_methods=self._saved_methods)
                await self._event_publisher.publish(
                    TransactionCanceledEvent(
                        order_id=order.id, user_id=order.user_id, answered=answered
                    )
                )
        logger.info(f"Saved-card order '{order.id}' ended {status.value}")

    async def _give_up(self, order: TransactionDto) -> None:
        async with self._uow:
            if not await self._leave_pending(order, TransactionStatus.FAILED):
                return
            await self._event_publisher.publish(
                SavedChargeUnknownEvent(
                    order_id=order.id,
                    user_id=order.user_id,
                    amount=str(order.final_price),
                    currency=order.currency,
                )
            )
        logger.warning(f"Saved-card order '{order.id}' closed with its outcome unknown")

    async def _leave_pending(self, order: TransactionDto, status: TransactionStatus) -> bool:
        if not await self._transactions.mark_status_if(
            order.id, status, current=frozenset({TransactionStatus.PENDING})
        ):
            return False
        await give_back_purchase_discount(self._users, self._transactions, order)
        return True

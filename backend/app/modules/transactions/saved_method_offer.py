from datetime import UTC, datetime
from typing import Final

from app.core.enums import PaymentGatewayType
from app.core.error_codes import ErrorCode
from app.core.exceptions import ValidationError
from app.core.utils.time import datetime_now
from app.modules.gateways import (
    GatewayRepository,
    yookassa_payment_methods,
    yookassa_recurring_enabled,
    yookassa_recurring_required,
)
from app.modules.saved_methods import SavedMethodDto, SavedMethodRepository, same_card
from app.modules.settings import SettingsRepository
from app.modules.transactions.dto import SavedMethodOfferDto
from app.modules.transactions.gateways.yookassa import YooKassaGateway
from app.modules.transactions.repository import TransactionRepository

_NEVER: Final[datetime] = datetime.min.replace(tzinfo=UTC)


class SavedMethodOffers:
    """The customer's cards this channel can charge without the payment page."""

    def __init__(
        self,
        saved_method_repository: SavedMethodRepository,
        gateway_repository: GatewayRepository,
        settings_repository: SettingsRepository,
        transaction_repository: TransactionRepository,
    ) -> None:
        self._saved_methods = saved_method_repository
        self._gateways = gateway_repository
        self._settings = settings_repository
        self._transactions = transaction_repository

    async def available(self, user_id: int, *, in_telegram: bool) -> list[SavedMethodOfferDto]:
        chargeable = await self._chargeable(user_id, in_telegram=in_telegram)
        if len(chargeable) > 1:
            # paid with last first: checkout starts on it; never used ones keep newest first
            last_paid = await self._transactions.last_paid_by_saved_method(user_id)
            chargeable.sort(
                key=lambda pair: last_paid.get(pair[0].id, _NEVER),
                reverse=True,
            )
        shown: list[SavedMethodDto] = []
        offers: list[SavedMethodOfferDto] = []
        for card, offer in chargeable:
            if not any(same_card(card, other) for other in shown):
                shown.append(card)
                offers.append(offer)
        return offers

    async def require(
        self, user_id: int, method_id: int, *, in_telegram: bool
    ) -> tuple[SavedMethodDto, SavedMethodOfferDto]:
        for card, offer in await self._chargeable(user_id, in_telegram=in_telegram):
            if card.id == method_id:
                return card, offer
        raise ValidationError(
            "This saved card can't be used for this payment",
            code=ErrorCode.SAVED_METHOD_NOT_AVAILABLE,
        )

    async def _chargeable(
        self, user_id: int, *, in_telegram: bool
    ) -> list[tuple[SavedMethodDto, SavedMethodOfferDto]]:
        gateway = await self._gateways.get_by_type(PaymentGatewayType.YOOKASSA)
        if not (
            gateway.is_active
            and gateway.is_configured
            and gateway.offered_in(in_telegram=in_telegram)
            # read off this row: a shop without one-tap payments pays for one query
            and gateway.flags.get("one_tap_enabled", False)
            and yookassa_recurring_enabled(gateway.values)
        ):
            return []
        settings = await self._gateways.get_raw_settings(PaymentGatewayType.YOOKASSA)
        shop_id = YooKassaGateway.account_for(settings, in_telegram=in_telegram)
        sold = yookassa_payment_methods(settings)
        shop_settings = await self._settings.get_shop_settings()
        now = datetime_now()
        return [
            (
                card,
                SavedMethodOfferDto(
                    saved_method_id=card.id,
                    gateway_type=PaymentGatewayType.YOOKASSA,
                    currency=YooKassaGateway.currency,
                    kind=card.kind,
                    last4=card.last4,
                    expiry_month=card.expiry_month,
                    expiry_year=card.expiry_year,
                    # priced as the row the customer would otherwise pick
                    payment_method=card.kind if card.kind in sold else None,
                    requires_email=shop_settings.payment_email is None
                    and YooKassaGateway.requires_customer_email(settings),
                    asks_email=shop_settings.payment_email is None,
                    recurring_available=yookassa_recurring_enabled(settings),
                    recurring_required=yookassa_recurring_required(settings),
                ),
            )
            for card in await self._saved_methods.list_by_user(user_id)
            if card.one_tap
            and card.shop_id == shop_id
            and not card.expired(now)
            # None is the full payment page, which takes any kind
            and (not sold or card.kind in sold or None in sold)
        ]

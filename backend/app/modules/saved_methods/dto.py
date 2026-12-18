from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from pydantic import Field

from app.core.dto import BaseDto
from app.core.enums import PaymentMethodKind, PurchaseChannel


class SavedMethodDto(BaseDto):
    id: int
    user_id: int
    shop_id: str
    provider_method_id: str = Field(repr=False)
    source_transaction_id: Optional[int]
    kind: Optional[PaymentMethodKind]
    last4: Optional[str]
    expiry_month: Optional[int]
    expiry_year: Optional[int]
    one_tap: bool

    def expired(self, now: datetime) -> bool:
        # valid through the last day of its month; no date, nothing to tell by
        if self.expiry_year is None or self.expiry_month is None:
            return False
        return (self.expiry_year, self.expiry_month) < (now.year, now.month)


@dataclass(frozen=True, kw_only=True)
class CardLabelDto:
    last4: Optional[str] = None
    expiry_month: Optional[int] = None
    expiry_year: Optional[int] = None


@dataclass(frozen=True, kw_only=True)
class CreateSavedMethodDto:
    user_id: int
    shop_id: str
    provider_method_id: str = field(repr=False)
    source_transaction_id: Optional[int]
    kind: Optional[PaymentMethodKind]
    last4: Optional[str]
    expiry_month: Optional[int]
    expiry_year: Optional[int]


@dataclass(frozen=True, kw_only=True)
class OwnSavedMethodDto:
    # the newest copy stands for the card; removing it removes them all
    id: int
    kind: Optional[PaymentMethodKind]
    last4: Optional[str]
    expiry_month: Optional[int]
    expiry_year: Optional[int]
    one_tap: bool
    auto_renew_subscription_ids: list[int]


@dataclass(frozen=True, kw_only=True)
class RemoveSavedMethodDto:
    method_id: int
    channel: PurchaseChannel
    # None in the bot: Telegram doesn't share it
    client_ip: Optional[str] = None

from dataclasses import dataclass, field
from typing import Optional

from pydantic import Field

from app.core.dto import BaseDto
from app.core.enums import PaymentMethodKind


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

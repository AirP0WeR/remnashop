from typing import Optional

from app.core.dto import ResponseModel
from app.core.enums import PaymentMethodKind


class SavedMethodResponse(ResponseModel):
    id: int
    # null: a method YooKassa named that we have no name for
    kind: Optional[PaymentMethodKind]
    last4: Optional[str]
    expiry_month: Optional[int]
    expiry_year: Optional[int]
    # the customer agreed to pay with it without the payment page
    one_tap: bool
    # removing the card switches auto-renewal off on them
    auto_renew_subscription_ids: list[int]


class SavedMethodListResponse(ResponseModel):
    items: list[SavedMethodResponse]
    total: int

from dataclasses import dataclass
from typing import ClassVar, Optional

from app.core.enums import PaymentMethodKind
from app.core.events import EventCategory, UserEvent


@dataclass(frozen=True, kw_only=True)
class SavedMethodRemovedEvent(UserEvent):
    category: ClassVar[EventCategory] = EventCategory.PAYMENT
    kind: Optional[PaymentMethodKind]
    last4: Optional[str]
    # auto-renewal was switched off on them
    subscription_ids: list[int]

from dataclasses import dataclass
from typing import ClassVar, Literal

from app.core.events import ActorEvent, EventCategory


@dataclass(frozen=True, kw_only=True)
class SupportTicketChangedEvent(ActorEvent):
    category: ClassVar[EventCategory] = EventCategory.USER
    ticket_id: int
    action: Literal["reply", "close"]

from dataclasses import dataclass
from datetime import datetime

from app.core.dto import BaseDto, TimestampMixin


class TicketDto(BaseDto, TimestampMixin):
    user_id: int
    subject: str
    closed: bool
    answered: bool


class MessageDto(BaseDto):
    staff: bool
    body: str
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class TicketPageDto:
    page: int
    page_size: int


@dataclass(frozen=True, kw_only=True)
class ReadTicketDto(TicketPageDto):
    ticket_id: int


@dataclass(frozen=True, kw_only=True)
class ConversationDto:
    ticket: TicketDto
    items: list[MessageDto]
    total: int


@dataclass(frozen=True, kw_only=True)
class OpenTicketDto:
    subject: str
    body: str


@dataclass(frozen=True, kw_only=True)
class ReplyDto:
    ticket_id: int
    body: str

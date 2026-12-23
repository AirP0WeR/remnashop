from datetime import datetime

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import BaseSql
from app.core.db.timestamp import NOW_FUNC, TimestampMixin


class SupportTicket(BaseSql, TimestampMixin):
    __tablename__ = "support_tickets"
    __table_args__ = (
        Index("ix_support_tickets_user_updated", "user_id", "updated_at", "id"),
        Index("ix_support_tickets_queue", "closed", "answered", "updated_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    subject: Mapped[str] = mapped_column(String(90))
    closed: Mapped[bool] = mapped_column(default=False)
    answered: Mapped[bool] = mapped_column(default=False)


class SupportMessage(BaseSql):
    __tablename__ = "support_messages"
    __table_args__ = (Index("ix_support_messages_ticket_id_id", "ticket_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("support_tickets.id", ondelete="CASCADE"))
    staff: Mapped[bool]
    body: Mapped[str] = mapped_column(String(3000))
    created_at: Mapped[datetime] = mapped_column(server_default=NOW_FUNC)

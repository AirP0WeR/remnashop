from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import BaseSql
from app.core.db.timestamp import TimestampMixin


class RecurringPayment(BaseSql, TimestampMixin):
    __tablename__ = "recurring_payments"

    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), primary_key=True
    )
    source_transaction_id: Mapped[Optional[int]] = mapped_column(ForeignKey("transactions.id"))
    saved_method_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("saved_payment_methods.id", ondelete="SET NULL"), index=True
    )
    # outlives the card: a payment already sent is still polled in its shop
    shop_id: Mapped[str] = mapped_column(String(128), default="", server_default="")
    consent_id: Mapped[Optional[int]] = mapped_column(ForeignKey("recurring_consents.id"))
    enabled: Mapped[bool] = mapped_column(default=False, server_default="false")
    customer_disabled: Mapped[bool] = mapped_column(default=False, server_default="false")
    disabled_at: Mapped[Optional[datetime]]
    # our reason code, never a provider body
    last_error: Mapped[Optional[str]] = mapped_column(String(64))
    pending_transaction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id"), unique=True
    )
    # set before the request: from here on the charge may have reached YooKassa
    submitted_at: Mapped[Optional[datetime]]
    first_failure_at: Mapped[Optional[datetime]]
    retry_count: Mapped[int] = mapped_column(default=0, server_default="0")
    # the expiry this cycle pays for
    cycle_expire_at: Mapped[Optional[datetime]]
    pending_since: Mapped[Optional[datetime]]
    upcoming_notified_for: Mapped[Optional[datetime]]
    # queue claim only, apart from the schedule and the bank retry deadline
    leased_until: Mapped[Optional[datetime]]
    bank_retry_at: Mapped[Optional[datetime]]
    next_attempt_at: Mapped[datetime] = mapped_column(index=True)

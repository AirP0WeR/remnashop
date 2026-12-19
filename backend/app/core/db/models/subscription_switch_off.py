from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import BaseSql
from app.core.db.timestamp import NOW_FUNC


class SubscriptionSwitchOff(BaseSql):
    """One reason a subscription is switched off; it is back on once none is active.
    A lifted row stays as the record of how long that reason held."""

    __tablename__ = "subscription_switch_offs"
    __table_args__ = (
        Index(
            "ux_subscription_switch_offs_active",
            "subscription_id",
            "source",
            unique=True,
            postgresql_where=text("lifted_at IS NULL"),
        ),
        # the hold sweep's end lookup
        Index(
            "ix_subscription_switch_offs_until_active",
            "until",
            postgresql_where=text("lifted_at IS NULL AND until IS NOT NULL"),
        ),
        CheckConstraint("(reason IS NOT NULL) = (source = 'ADMIN')", name="reason_only_admin"),
        CheckConstraint(
            "source = 'ADMIN' OR (until IS NULL AND comment IS NULL)", name="terms_only_admin"
        ),
        CheckConstraint("source = 'ADMIN' OR NOT return_days", name="return_days_only_admin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), index=True
    )
    # ENUM: SwitchOffSource
    source: Mapped[str] = mapped_column(String(16))
    until: Mapped[Optional[datetime]]
    # ENUM: HoldReason
    reason: Mapped[Optional[str]] = mapped_column(String(32))
    comment: Mapped[Optional[str]] = mapped_column(String(500))
    notify_customer: Mapped[bool] = mapped_column(default=True, server_default="true")
    # lifting the pause moves the expiry on by the time it held
    return_days: Mapped[bool] = mapped_column(default=False, server_default="false")
    actor_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=NOW_FUNC)
    lifted_at: Mapped[Optional[datetime]]
    # ENUM: SwitchOffLiftedBy
    lifted_by: Mapped[Optional[str]] = mapped_column(String(16))

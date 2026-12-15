from typing import Optional

from sqlalchemy import ForeignKey, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import BaseSql
from app.core.db.encrypted_string import EncryptedString
from app.core.db.timestamp import TimestampMixin
from app.core.enums import PaymentMethodKind


class SavedPaymentMethod(BaseSql, TimestampMixin):
    __tablename__ = "saved_payment_methods"

    id: Mapped[int] = mapped_column(primary_key=True)
    # moves with an account merge
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # the YooKassa shop that saved it: no other shop can charge it
    shop_id: Mapped[str] = mapped_column(String(128))
    # never rewritten: a repeated charge must send the same body under its key
    provider_method_id: Mapped[str] = mapped_column(EncryptedString())
    # the order that saved it, so settling that order twice saves one card
    source_transaction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), unique=True
    )
    kind: Mapped[Optional[PaymentMethodKind]]
    last4: Mapped[Optional[str]] = mapped_column(String(4))
    expiry_month: Mapped[Optional[int]] = mapped_column(SmallInteger)
    expiry_year: Mapped[Optional[int]] = mapped_column(SmallInteger)
    # the customer agreed to pay with it without the gateway's page
    one_tap: Mapped[bool] = mapped_column(default=False, server_default="false")

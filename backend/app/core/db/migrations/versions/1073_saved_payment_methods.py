from typing import Final, Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "1073"
down_revision: Union[str, None] = "1072"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_KIND: Final[postgresql.ENUM] = postgresql.ENUM(name="paymentmethodkind", create_type=False)

# the stored ciphertext moves as it is: nothing here decrypts a token
_MANDATE_CARDS: Final[str] = """
    INSERT INTO saved_payment_methods
        (user_id, shop_id, provider_method_id, source_transaction_id, kind, mandate_id)
    SELECT
        s.user_id,
        rp.shop_id,
        rp.payment_method_id,
        CASE
            WHEN row_number() OVER (
                PARTITION BY rp.source_transaction_id ORDER BY rp.subscription_id
            ) = 1 THEN rp.source_transaction_id
        END,
        t.payment_method,
        rp.subscription_id
    FROM recurring_payments rp
    JOIN subscriptions s ON s.id = rp.subscription_id
    LEFT JOIN transactions t ON t.id = rp.source_transaction_id
    WHERE rp.payment_method_id IS NOT NULL
"""
# paid and not issued yet: its mandate is made from this card once it is
_UNDELIVERED_CARDS: Final[str] = """
    INSERT INTO saved_payment_methods
        (user_id, shop_id, provider_method_id, source_transaction_id, kind)
    SELECT user_id, payment_method_shop_id, saved_payment_method_id, id, payment_method
    FROM transactions
    WHERE status = 'PAID'
        AND fulfilled_at IS NULL
        AND saved_payment_method_id IS NOT NULL
        AND payment_method_shop_id IS NOT NULL
    ON CONFLICT (source_transaction_id) DO NOTHING
"""
_LINK_MANDATES: Final[str] = """
    UPDATE recurring_payments rp SET saved_method_id = m.id
    FROM saved_payment_methods m WHERE m.mandate_id = rp.subscription_id
"""
_LINK_ORDERS: Final[str] = """
    UPDATE transactions t SET saved_method_id = m.id
    FROM saved_payment_methods m WHERE m.source_transaction_id = t.id
"""
_RESTORE_MANDATES: Final[str] = """
    UPDATE recurring_payments rp SET payment_method_id = m.provider_method_id
    FROM saved_payment_methods m WHERE m.id = rp.saved_method_id
"""
_RESTORE_ORDERS: Final[str] = """
    UPDATE transactions t
    SET saved_payment_method_id = m.provider_method_id, payment_method_shop_id = m.shop_id
    FROM saved_payment_methods m WHERE m.source_transaction_id = t.id
"""


def upgrade() -> None:
    op.create_table(
        "saved_payment_methods",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("shop_id", sa.String(length=128), nullable=False),
        sa.Column("provider_method_id", sa.String(), nullable=False),
        sa.Column("source_transaction_id", sa.Integer(), nullable=True),
        sa.Column("kind", _KIND, nullable=True),
        sa.Column("last4", sa.String(length=4), nullable=True),
        sa.Column("expiry_month", sa.SmallInteger(), nullable=True),
        sa.Column("expiry_year", sa.SmallInteger(), nullable=True),
        sa.Column("one_tap", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("timezone('UTC', now())"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("timezone('UTC', now())"),
            nullable=False,
        ),
        # dropped below, once the mandates are linked
        sa.Column("mandate_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_transaction_id"],
            ["transactions.id"],
            name=op.f("fk_saved_payment_methods_source_transaction_id_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_saved_payment_methods_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_saved_payment_methods")),
        sa.UniqueConstraint(
            "source_transaction_id",
            name=op.f("ux_saved_payment_methods_source_transaction_id"),
        ),
    )
    op.add_column("recurring_payments", sa.Column("saved_method_id", sa.Integer(), nullable=True))
    op.add_column("transactions", sa.Column("saved_method_id", sa.Integer(), nullable=True))
    op.add_column(
        "transactions", sa.Column("saved_charge_at", sa.DateTime(timezone=True), nullable=True)
    )

    for statement in (_MANDATE_CARDS, _UNDELIVERED_CARDS, _LINK_MANDATES, _LINK_ORDERS):
        op.execute(statement)

    op.drop_column("saved_payment_methods", "mandate_id")
    op.drop_column("recurring_payments", "payment_method_id")
    op.drop_column("transactions", "saved_payment_method_id")
    op.drop_column("transactions", "payment_method_shop_id")

    op.create_index(op.f("ix_saved_payment_methods_user_id"), "saved_payment_methods", ["user_id"])
    for table in ("recurring_payments", "transactions"):
        op.create_index(op.f(f"ix_{table}_saved_method_id"), table, ["saved_method_id"])
        op.create_foreign_key(
            op.f(f"fk_{table}_saved_method_id_saved_payment_methods"),
            table,
            "saved_payment_methods",
            ["saved_method_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    op.add_column(
        "transactions", sa.Column("payment_method_shop_id", sa.String(128), nullable=True)
    )
    op.add_column("transactions", sa.Column("saved_payment_method_id", sa.String(), nullable=True))
    op.add_column("recurring_payments", sa.Column("payment_method_id", sa.String(), nullable=True))

    op.execute(_RESTORE_MANDATES)
    op.execute(_RESTORE_ORDERS)

    for table in ("transactions", "recurring_payments"):
        op.drop_constraint(
            op.f(f"fk_{table}_saved_method_id_saved_payment_methods"), table, type_="foreignkey"
        )
        op.drop_index(op.f(f"ix_{table}_saved_method_id"), table_name=table)
        op.drop_column(table, "saved_method_id")
    op.drop_column("transactions", "saved_charge_at")
    op.drop_table("saved_payment_methods")

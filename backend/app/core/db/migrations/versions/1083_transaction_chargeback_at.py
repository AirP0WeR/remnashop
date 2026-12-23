from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1083"
down_revision: Union[str, None] = "1082"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "transactions", sa.Column("chargeback_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_transactions_chargeback_at",
        "transactions",
        ["chargeback_at"],
        postgresql_where=sa.text("chargeback_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_chargeback_at", table_name="transactions")
    op.drop_column("transactions", "chargeback_at")

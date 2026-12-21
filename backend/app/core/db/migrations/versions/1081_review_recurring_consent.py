from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1081"
down_revision: Union[str, None] = "1080"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "cabinet_auth_settings",
        sa.Column("review_recurring_consent", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("cabinet_auth_settings", "review_recurring_consent")

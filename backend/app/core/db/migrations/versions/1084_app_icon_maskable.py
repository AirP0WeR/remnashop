from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1084"
down_revision: Union[str, None] = "1083"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "appearance_settings",
        sa.Column("app_icon_maskable", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("appearance_settings", "app_icon_maskable")

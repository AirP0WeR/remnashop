from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "1075"
down_revision: Union[str, None] = "1074"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "appearance_settings",
        sa.Column("theme_colors", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("appearance_settings", sa.Column("custom_css", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("appearance_settings", "custom_css")
    op.drop_column("appearance_settings", "theme_colors")

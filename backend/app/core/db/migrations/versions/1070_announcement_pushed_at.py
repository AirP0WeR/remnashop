from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1070"
down_revision: Union[str, None] = "1069"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "announcements", sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("announcements", "pushed_at")

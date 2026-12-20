from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1079"
down_revision: Union[str, None] = "1078"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "event_log_entries", sa.Column("bulk_job_id", sa.String(length=36), nullable=True)
    )
    op.create_index(
        "ix_event_log_entries_bulk_job_id",
        "event_log_entries",
        ["bulk_job_id"],
        unique=False,
        postgresql_where=sa.text("bulk_job_id IS NOT NULL"),
    )
    op.add_column("event_outbox", sa.Column("bulk_job_id", sa.String(length=36), nullable=True))


def downgrade() -> None:
    op.drop_column("event_outbox", "bulk_job_id")
    op.drop_index(
        "ix_event_log_entries_bulk_job_id",
        table_name="event_log_entries",
        postgresql_where=sa.text("bulk_job_id IS NOT NULL"),
    )
    op.drop_column("event_log_entries", "bulk_job_id")

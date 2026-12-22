from typing import Final, Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1082"
down_revision: Union[str, None] = "1081"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# rewards paid out before the columns existed
_BACKFILL: Final[str] = """
    UPDATE users
    SET invitee_reward_points = received.points, invitee_reward_days = received.days
    FROM (
        SELECT
            target_id,
            coalesce(sum((payload ->> 'amount')::int)
                FILTER (WHERE payload ->> 'reward_type' = 'POINTS'), 0) AS points,
            coalesce(sum((payload ->> 'amount')::int)
                FILTER (WHERE payload ->> 'reward_type' = 'EXTRA_DAYS'), 0) AS days
        FROM event_log_entries
        WHERE event_type = 'InviteeRewardIssuedEvent'
        GROUP BY target_id
    ) AS received
    WHERE users.id = received.target_id
"""


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("invitee_reward_points", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("invitee_reward_days", sa.Integer(), server_default="0", nullable=False),
    )
    op.execute(_BACKFILL)


def downgrade() -> None:
    op.drop_column("users", "invitee_reward_days")
    op.drop_column("users", "invitee_reward_points")

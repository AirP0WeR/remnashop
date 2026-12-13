from typing import Final, Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1072"
down_revision: Union[str, None] = "1071"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TRIGGER: Final[sa.Enum] = sa.Enum("REGISTRATION", "FIRST_PURCHASE", name="inviteerewardtrigger")


def upgrade() -> None:
    _TRIGGER.create(op.get_bind())
    op.add_column(
        "referral_settings",
        sa.Column(
            "invitee_reward_trigger", _TRIGGER, server_default="REGISTRATION", nullable=False
        ),
    )
    op.add_column(
        "referrals",
        sa.Column("invitee_reward_due", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("referrals", "invitee_reward_due")
    op.drop_column("referral_settings", "invitee_reward_trigger")
    _TRIGGER.drop(op.get_bind())

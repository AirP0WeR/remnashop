from typing import Final, Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1071"
down_revision: Union[str, None] = "1070"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LINK_MODE: Final[sa.Enum] = sa.Enum("PERMANENT", "ONE_TIME", name="referrallinkmode")


def upgrade() -> None:
    op.create_table(
        "referral_invites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(length=12), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by_id", sa.Integer(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_referral_invites_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["used_by_id"],
            ["users.id"],
            name=op.f("fk_referral_invites_used_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_referral_invites")),
        sa.UniqueConstraint("token", name=op.f("ux_referral_invites_token")),
    )
    op.create_index(
        op.f("ix_referral_invites_owner_id"), "referral_invites", ["owner_id"], unique=False
    )
    op.create_index(
        op.f("ix_referral_invites_used_by_id"), "referral_invites", ["used_by_id"], unique=False
    )
    _LINK_MODE.create(op.get_bind())
    op.add_column(
        "referral_settings",
        sa.Column("link_mode", _LINK_MODE, server_default="PERMANENT", nullable=False),
    )
    op.add_column(
        "referral_settings",
        sa.Column("invite_ttl_hours", sa.SmallInteger(), server_default="24", nullable=False),
    )
    op.add_column(
        "referral_settings",
        sa.Column("invite_max_active", sa.SmallInteger(), server_default="3", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("referral_settings", "invite_max_active")
    op.drop_column("referral_settings", "invite_ttl_hours")
    op.drop_column("referral_settings", "link_mode")
    _LINK_MODE.drop(op.get_bind())
    op.drop_index(op.f("ix_referral_invites_used_by_id"), table_name="referral_invites")
    op.drop_index(op.f("ix_referral_invites_owner_id"), table_name="referral_invites")
    op.drop_table("referral_invites")

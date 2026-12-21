from typing import Final, Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1080"
down_revision: Union[str, None] = "1079"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MOVE_IN: Final[tuple[str, ...]] = (
    """
    INSERT INTO subscription_switch_offs (subscription_id, source, created_at)
    SELECT id, 'EXPIRY', expiry_disabled_at FROM subscriptions
    WHERE expiry_disabled_at IS NOT NULL AND status <> 'DELETED'
    """,
    # the flag outlived a switch-on by the panel; only a row still off was paused by it
    """
    INSERT INTO subscription_switch_offs (subscription_id, source, created_at)
    SELECT id, 'CHANNEL', updated_at FROM subscriptions
    WHERE paused_by_channel_leave AND status = 'DISABLED'
    """,
    # an admin's switch-off and a blacklist one look the same in old rows
    """
    INSERT INTO subscription_switch_offs (subscription_id, source, created_at)
    SELECT s.id, 'PANEL', s.updated_at FROM subscriptions s
    WHERE s.status = 'DISABLED'
      AND NOT EXISTS (SELECT 1 FROM subscription_switch_offs o WHERE o.subscription_id = s.id)
    """,
)

_MOVE_OUT: Final[tuple[str, ...]] = (
    """
    UPDATE subscriptions s SET expiry_disabled_at = o.created_at
    FROM subscription_switch_offs o
    WHERE o.subscription_id = s.id AND o.source = 'EXPIRY' AND o.lifted_at IS NULL
    """,
    """
    UPDATE subscriptions s SET paused_by_channel_leave = true
    FROM subscription_switch_offs o
    WHERE o.subscription_id = s.id AND o.source = 'CHANNEL' AND o.lifted_at IS NULL
    """,
)


def upgrade() -> None:
    op.create_table(
        "subscription_switch_offs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("subscription_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=32), nullable=True),
        sa.Column("comment", sa.String(length=500), nullable=True),
        sa.Column("notify_customer", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("return_days", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("timezone('UTC', now())"),
            nullable=False,
        ),
        sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lifted_by", sa.String(length=16), nullable=True),
        sa.CheckConstraint(
            "(reason IS NOT NULL) = (source = 'ADMIN')",
            name=op.f("ck_subscription_switch_offs_reason_only_admin"),
        ),
        sa.CheckConstraint(
            "source = 'ADMIN' OR (until IS NULL AND comment IS NULL)",
            name=op.f("ck_subscription_switch_offs_terms_only_admin"),
        ),
        sa.CheckConstraint(
            "source = 'ADMIN' OR NOT return_days",
            name=op.f("ck_subscription_switch_offs_return_days_only_admin"),
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_subscription_switch_offs_actor_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["subscriptions.id"],
            name=op.f("fk_subscription_switch_offs_subscription_id_subscriptions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subscription_switch_offs")),
    )
    op.create_index(
        op.f("ix_subscription_switch_offs_actor_id"),
        "subscription_switch_offs",
        ["actor_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_subscription_switch_offs_subscription_id"),
        "subscription_switch_offs",
        ["subscription_id"],
        unique=False,
    )
    op.create_index(
        "ux_subscription_switch_offs_active",
        "subscription_switch_offs",
        ["subscription_id", "source"],
        unique=True,
        postgresql_where=sa.text("lifted_at IS NULL"),
    )
    op.create_index(
        "ix_subscription_switch_offs_until_active",
        "subscription_switch_offs",
        ["until"],
        unique=False,
        postgresql_where=sa.text("lifted_at IS NULL AND until IS NOT NULL"),
    )
    for statement in _MOVE_IN:
        op.execute(statement)
    op.drop_column("subscriptions", "expiry_disabled_at")
    op.drop_column("subscriptions", "paused_by_channel_leave")


def downgrade() -> None:
    op.add_column(
        "subscriptions",
        sa.Column("paused_by_channel_leave", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "subscriptions",
        sa.Column("expiry_disabled_at", sa.DateTime(timezone=True), nullable=True),
    )
    for statement in _MOVE_OUT:
        op.execute(statement)
    op.drop_table("subscription_switch_offs")

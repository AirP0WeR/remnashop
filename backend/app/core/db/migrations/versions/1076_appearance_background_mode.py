from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1076"
down_revision: Union[str, None] = "1075"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BACKGROUND_MODE = sa.Enum("ANIMATED", "STATIC", "SOLID", name="backgroundmode")


def upgrade() -> None:
    _BACKGROUND_MODE.create(op.get_bind())
    op.add_column(
        "appearance_settings",
        sa.Column("background_mode", _BACKGROUND_MODE, server_default="ANIMATED", nullable=False),
    )
    op.execute("UPDATE appearance_settings SET background_mode = 'STATIC' WHERE NOT shader_enabled")
    op.drop_column("appearance_settings", "shader_enabled")
    op.add_column(
        "appearance_settings",
        sa.Column("theme_enabled", sa.Boolean(), server_default="false", nullable=False),
    )
    op.execute(
        "UPDATE appearance_settings SET theme_enabled = true "
        "WHERE theme_colors IS NOT NULL OR custom_css IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("appearance_settings", "theme_enabled")
    op.add_column(
        "appearance_settings",
        sa.Column("shader_enabled", sa.Boolean(), server_default="true", nullable=False),
    )
    op.execute(
        "UPDATE appearance_settings SET shader_enabled = false WHERE background_mode <> 'ANIMATED'"
    )
    op.drop_column("appearance_settings", "background_mode")
    _BACKGROUND_MODE.drop(op.get_bind())

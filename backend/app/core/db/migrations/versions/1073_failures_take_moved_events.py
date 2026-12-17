from typing import Final, Sequence, Union

from alembic import op

revision: str = "1073"
down_revision: Union[str, None] = "1072"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# unissued paid orders and failed broadcasts moved to "failures": a saved matrix keeps
# reaching its admin wherever "money" or "broadcasts" did
_WIDEN_FAILURES: Final[str] = """
UPDATE users
SET notification_channels = jsonb_set(
    notification_channels,
    '{failures}',
    (
        SELECT coalesce(jsonb_agg(DISTINCT channel ORDER BY channel), '[]'::jsonb)
        FROM jsonb_array_elements_text(
            coalesce(notification_channels -> 'failures', '[]'::jsonb)
            || coalesce(notification_channels -> 'money', '[]'::jsonb)
            || coalesce(notification_channels -> 'broadcasts', '[]'::jsonb)
        ) AS channel
        WHERE channel IN ('push', 'telegram')
    )
)
WHERE notification_channels ? 'failures'
"""


def upgrade() -> None:
    op.execute(_WIDEN_FAILURES)


def downgrade() -> None:
    # a widened channel can't be told from one the admin chose; keeping it loses nothing
    pass

from typing import Sequence, Union

from alembic import op

revision: str = "1074"
down_revision: Union[str, None] = "1073"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE legaldocumentkind ADD VALUE IF NOT EXISTS 'PERSONAL_DATA_CONSENT' "
        "AFTER 'PRIVACY_POLICY'"
    )


# Postgres can't drop an enum label: the type is rebuilt without it, dropping the rows
# that use it first.
def downgrade() -> None:
    op.execute(
        "DELETE FROM legal_acceptances WHERE revision_id IN "
        "(SELECT id FROM legal_document_revisions WHERE kind = 'PERSONAL_DATA_CONSENT')"
    )
    op.execute("DELETE FROM legal_document_revisions WHERE kind = 'PERSONAL_DATA_CONSENT'")
    op.execute("DELETE FROM legal_documents WHERE kind = 'PERSONAL_DATA_CONSENT'")
    op.execute("ALTER TYPE legaldocumentkind RENAME TO legaldocumentkind_old")
    op.execute(
        "CREATE TYPE legaldocumentkind AS ENUM "
        "('OFFER', 'USER_AGREEMENT', 'PRIVACY_POLICY', 'RECURRING_TERMS')"
    )
    for table in ("legal_documents", "legal_document_revisions"):
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN kind TYPE legaldocumentkind "
            "USING kind::text::legaldocumentkind"
        )
    op.execute("DROP TYPE legaldocumentkind_old")

"""Create site_assistant_questions: redacted question records with optional
feedback, purged after 90 days (site-assistant-feedback, group 3)

Revision ID: 022_site_assistant_questions
Revises: 021_excel_extract_v5_isocur
Create Date: 2026-11-29 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from shared.db.type_decorators import GUID

# NOTE: revision id must stay <=32 chars — alembic_version.version_num is varchar(32).
revision: str = "022_site_assistant_questions"
down_revision: Union[str, Sequence[str], None] = "021_excel_extract_v5_isocur"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "site_assistant_questions",
        sa.Column("id", GUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("persona", sa.String(), nullable=True),
        sa.Column("country", sa.CHAR(2), nullable=True),
        sa.Column("retrieved", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("cited_ids", sa.JSON(), nullable=False),
        sa.Column("provider", sa.String(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("prompt_version", sa.String(), nullable=True),
        sa.Column("rating", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("rated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_site_assistant_questions_created_at",
        "site_assistant_questions",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_site_assistant_questions_created_at", table_name="site_assistant_questions")
    op.drop_table("site_assistant_questions")

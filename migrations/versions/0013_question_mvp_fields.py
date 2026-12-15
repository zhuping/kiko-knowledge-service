"""add MVP question primary knowledge and verification fields."""

import sqlalchemy as sa
from alembic import op

revision = "0013_question_mvp_fields"
down_revision = "0012_repair_question_draft"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    question_columns = {
        column["name"] for column in inspector.get_columns("question_revision")
    }
    if "primary_knowledge_id" not in question_columns:
        op.add_column(
            "question_revision",
            sa.Column("primary_knowledge_id", sa.Integer(), nullable=True),
        )
    if "mapping_source" not in question_columns:
        op.add_column(
            "question_revision",
            sa.Column(
                "mapping_source", sa.String(24), nullable=False, server_default="manual"
            ),
        )
    if "verification_status" not in question_columns:
        op.add_column(
            "question_revision",
            sa.Column(
                "verification_status",
                sa.String(24),
                nullable=False,
                server_default="unverified",
            ),
        )
    if "verification_note" not in question_columns:
        op.add_column(
            "question_revision",
            sa.Column("verification_note", sa.Text(), nullable=True),
        )

    question_knowledge_columns = {
        column["name"] for column in inspector.get_columns("question_knowledge")
    }
    if "role" not in question_knowledge_columns:
        op.add_column(
            "question_knowledge",
            sa.Column("role", sa.String(20), nullable=False, server_default="primary"),
        )

    release_columns = {
        column["name"] for column in inspector.get_columns("release_question_knowledge")
    }
    if "role" not in release_columns:
        op.add_column(
            "release_question_knowledge",
            sa.Column("role", sa.String(20), nullable=False, server_default="primary"),
        )


def downgrade() -> None:
    op.drop_column("release_question_knowledge", "role")
    op.drop_column("question_knowledge", "role")
    op.drop_column("question_revision", "verification_note")
    op.drop_column("question_revision", "verification_status")
    op.drop_column("question_revision", "mapping_source")
    op.drop_column("question_revision", "primary_knowledge_id")

"""add versioned question bank and knowledge point associations."""

import sqlalchemy as sa
from alembic import op

revision = "0010_question_bank"
down_revision = "0009_app_release_contract"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ponytail: 0001 uses current metadata for bootstrap; skip duplicate DDL on fresh databases.
    if "question_object" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "question_object",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("latest_revision_id", sa.Integer()),
        sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "question_revision",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("question_object.id"),
            nullable=False,
        ),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("question_type", sa.String(32), nullable=False),
        sa.Column("grade_term", sa.String(32), nullable=False),
        sa.Column("difficulty", sa.String(20), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("analysis", sa.Text()),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("question_id", "revision_no"),
    )
    op.create_index(
        "ix_question_revision_filter",
        "question_revision",
        ["grade_term", "question_type"],
    )
    op.create_table(
        "question_knowledge",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("question_object.id"),
            nullable=False,
        ),
        sa.Column(
            "knowledge_id",
            sa.Integer(),
            sa.ForeignKey("knowledge_object.id"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("question_id", "knowledge_id"),
    )
    op.create_index(
        "ix_question_knowledge_knowledge", "question_knowledge", ["knowledge_id"]
    )
    op.create_table(
        "release_question",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "release_id",
            sa.Integer(),
            sa.ForeignKey("release_version.id"),
            nullable=False,
        ),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("revision_id", sa.Integer(), nullable=False),
        sa.UniqueConstraint("release_id", "question_id"),
    )
    op.create_index(
        "ix_release_question_revision",
        "release_question",
        ["question_id", "revision_id"],
    )
    op.create_table(
        "release_question_knowledge",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "release_id",
            sa.Integer(),
            sa.ForeignKey("release_version.id"),
            nullable=False,
        ),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("knowledge_id", sa.Integer(), nullable=False),
        sa.Column("canonical_id", sa.String(8), nullable=False),
        sa.UniqueConstraint("release_id", "question_id", "knowledge_id"),
    )
    op.create_index(
        "ix_release_question_knowledge",
        "release_question_knowledge",
        ["release_id", "knowledge_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_release_question_knowledge", table_name="release_question_knowledge"
    )
    op.drop_table("release_question_knowledge")
    op.drop_index("ix_release_question_revision", table_name="release_question")
    op.drop_table("release_question")
    op.drop_index("ix_question_knowledge_knowledge", table_name="question_knowledge")
    op.drop_table("question_knowledge")
    op.drop_index("ix_question_revision_filter", table_name="question_revision")
    op.drop_table("question_revision")
    op.drop_table("question_object")

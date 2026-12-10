"""persist question-entry OCR drafts and source image layouts."""

import sqlalchemy as sa
from alembic import op

revision = "0011_question_entry_ocr"
down_revision = "0010_question_bank"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ponytail: 0001 may already bootstrap these tables through current metadata.
    if "question_source_image" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "question_source_image",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("question_object.id"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("image_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("ocr_raw_text", sa.Text(), nullable=False),
        sa.Column("ocr_layout", sa.JSON(), nullable=False),
        sa.Column("ocr_provider", sa.String(128), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_question_source_image_question",
        "question_source_image",
        ["question_id"],
    )
    op.create_table(
        "question_recognition_draft",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("image_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("ocr_raw_text", sa.Text(), nullable=False),
        sa.Column("ocr_layout", sa.JSON(), nullable=False),
        sa.Column("ocr_provider", sa.String(128), nullable=False),
        sa.Column(
            "suggested_knowledge_canonical_ids", sa.JSON(), nullable=False
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_question_recognition_draft_actor",
        "question_recognition_draft",
        ["created_by"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_question_recognition_draft_actor",
        table_name="question_recognition_draft",
    )
    op.drop_table("question_recognition_draft")
    op.drop_index(
        "ix_question_source_image_question", table_name="question_source_image"
    )
    op.drop_table("question_source_image")

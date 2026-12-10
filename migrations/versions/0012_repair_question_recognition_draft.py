"""repair the OCR draft table when the previous migration was partial."""

import sqlalchemy as sa
from alembic import op

revision = "0012_repair_question_draft"
down_revision = "0011_question_entry_ocr"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "question_recognition_draft" in sa.inspect(bind).get_table_names():
        return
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
    bind = op.get_bind()
    if "question_recognition_draft" not in sa.inspect(bind).get_table_names():
        return
    op.drop_index(
        "ix_question_recognition_draft_actor",
        table_name="question_recognition_draft",
    )
    op.drop_table("question_recognition_draft")

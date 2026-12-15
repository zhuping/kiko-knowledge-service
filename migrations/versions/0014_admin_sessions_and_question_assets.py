"""persist admin sessions and deduplicate OCR source images."""

import sqlalchemy as sa
from alembic import op

revision = "0014_admin_sessions_and_question_assets"
down_revision = "0013_question_mvp_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "admin_session" not in tables:
        op.create_table(
            "admin_session",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
    if "question_source_asset" not in tables:
        op.create_table(
            "question_source_asset",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("filename", sa.String(255), nullable=False),
            sa.Column("mime_type", sa.String(64), nullable=False),
            sa.Column("width", sa.Integer(), nullable=False),
            sa.Column("height", sa.Integer(), nullable=False),
            sa.Column("image_bytes", sa.LargeBinary(), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("ocr_raw_text", sa.Text(), nullable=False),
            sa.Column("ocr_provider", sa.String(128), nullable=False),
            sa.Column("created_by", sa.String(128), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
    source_columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("question_source_image")
    }
    if "source_asset_id" not in source_columns:
        op.add_column(
            "question_source_image",
            sa.Column(
                "source_asset_id",
                sa.Integer(),
                sa.ForeignKey("question_source_asset.id"),
                nullable=True,
            ),
        )
        op.create_index(
            "ix_question_source_image_asset",
            "question_source_image",
            ["source_asset_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    source_columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("question_source_image")
    }
    if "source_asset_id" in source_columns:
        op.drop_index(
            "ix_question_source_image_asset", table_name="question_source_image"
        )
        op.drop_column("question_source_image", "source_asset_id")
    if "question_source_asset" in sa.inspect(bind).get_table_names():
        op.drop_table("question_source_asset")
    if "admin_session" in sa.inspect(bind).get_table_names():
        op.drop_table("admin_session")

"""Retained revision slot for the current knowledge-service schema."""

revision = "0003_v1_revision_model"
down_revision = "0002_contract_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The service has not been deployed. Fresh databases are created by 0001;
    # old local databases must be recreated instead of being auto-translated.
    pass


def downgrade() -> None:
    pass

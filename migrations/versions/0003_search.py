"""Support deterministic top-k lookup of common single terms without a filesort."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"


def upgrade():
    if "term_top" not in {
        i["name"] for i in sa.inspect(op.get_bind()).get_indexes("video_terms")
    }:
        op.execute(
            "CREATE INDEX term_top ON video_terms (term, created_at DESC, video_id ASC)"
        )


def downgrade():
    op.drop_index("term_top", table_name="video_terms")

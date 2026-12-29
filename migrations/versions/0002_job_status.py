"""Persist progress, sanitized failure and timing for processing jobs."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
columns = {
    "stage": sa.String(32),
    "error_code": sa.String(80),
    "started_at": sa.BigInteger(),
    "finished_at": sa.BigInteger(),
}


def upgrade():
    present = {
        col["name"] for col in sa.inspect(op.get_bind()).get_columns("python_jobs")
    }
    for key, kind in columns.items():
        if key not in present:
            op.add_column("python_jobs", sa.Column(key, kind, nullable=True))


def downgrade():
    for key in reversed(columns):
        op.drop_column("python_jobs", key)

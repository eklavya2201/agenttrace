"""Phase 3: users, projects, and project scoping for keys and traces.

Everything that existed before accounts (demo runs, open-minted keys) is
backfilled into the 'proj_legacy' project, which stays publicly visible.
"""
import time

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("email", sa.Text, nullable=False, unique=True),
        sa.Column("pw_hash", sa.Text, nullable=False),
        sa.Column("created", sa.Float, nullable=False),
    )
    op.create_table(
        "projects",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("user_id", sa.Text, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("retention_days", sa.Integer),
        sa.Column("created", sa.Float, nullable=False),
    )
    projects = sa.table(
        "projects",
        sa.column("id", sa.Text), sa.column("user_id", sa.Text),
        sa.column("name", sa.Text), sa.column("retention_days", sa.Integer),
        sa.column("created", sa.Float),
    )
    op.bulk_insert(projects, [{
        "id": "proj_legacy", "user_id": None, "name": "Legacy / Demo",
        "retention_days": None, "created": time.time(),
    }])
    with op.batch_alter_table("traces") as b:
        b.add_column(sa.Column("project_id", sa.Text, nullable=False, server_default="proj_legacy"))
    with op.batch_alter_table("ingest_keys") as b:
        b.add_column(sa.Column("project_id", sa.Text, nullable=False, server_default="proj_legacy"))
    op.create_index("ix_traces_project", "traces", ["project_id"])
    op.create_index("ix_steps_trace", "steps", ["trace_id"])


def downgrade() -> None:
    op.drop_index("ix_steps_trace")
    op.drop_index("ix_traces_project")
    with op.batch_alter_table("ingest_keys") as b:
        b.drop_column("project_id")
    with op.batch_alter_table("traces") as b:
        b.drop_column("project_id")
    op.drop_table("projects")
    op.drop_table("users")

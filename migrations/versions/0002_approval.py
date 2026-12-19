"""Task-scoped approvals and local pin receipts."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.create_table(
        "runtime_approvals",
        sa.Column("approval_id", sa.Text, primary_key=True),
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("runtime_tasks.task_id"),
            nullable=False,
        ),
        *(
            sa.Column(n, sa.Text, nullable=False)
            for n in (
                "logical_id",
                "tool_name",
                "summary",
                "digest",
                "resource",
                "risk",
                "policy_version",
                "status",
            )
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("pinned_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("task_id", "logical_id"),
    )
    op.create_index("ix_approval_due", "runtime_approvals", ["status", "expires_at"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM runtime_approvals LIMIT 1")):
        raise RuntimeError("approval_history_present")
    op.drop_table("runtime_approvals")

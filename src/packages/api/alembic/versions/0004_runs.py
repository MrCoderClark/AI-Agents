"""Record queued test runs and their steps.

Revision ID: 0004_runs
Revises: 0003_agent_draft_graph
Create Date: 2026-11-28

A run snapshots the draft graph. It does not execute a node.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004_runs"
down_revision: str | Sequence[str] | None = "0003_agent_draft_graph"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MEMBER = """
workspace_id IN (
  SELECT workspace_id FROM workspace_members
  WHERE user_id = current_setting('app.user_id', true)
)
"""


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "run_steps",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.String(length=128), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("runtime", sa.String(length=16), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("tokens", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("artefact_ref", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], ondelete="CASCADE"
        ),
    )
    op.execute(
        "CREATE INDEX ix_runs_agent_started "
        "ON runs (agent_id, started_at DESC, id DESC)"
    )
    op.execute("CREATE INDEX ix_run_steps_run_ordinal ON run_steps (run_id, ordinal)")
    for table, prefix in (("runs", "run"), ("run_steps", "run_step")):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        for command in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            check = (
                "USING" if command in {"SELECT", "UPDATE", "DELETE"} else "WITH CHECK"
            )
            extra = f" WITH CHECK ({_MEMBER})" if command == "UPDATE" else ""
            op.execute(
                f"""
                CREATE POLICY {prefix}_{command.lower()} ON {table}
                FOR {command}
                {check} ({_MEMBER})
                {extra}
                """
            )


def downgrade() -> None:
    for prefix in ("run_step", "run"):
        for command in ("select", "insert", "update", "delete"):
            table = "run_steps" if prefix == "run_step" else "runs"
            op.execute(f"DROP POLICY IF EXISTS {prefix}_{command} ON {table}")
    op.execute("DROP INDEX IF EXISTS ix_run_steps_run_ordinal")
    op.execute("DROP INDEX IF EXISTS ix_runs_agent_started")
    op.drop_table("run_steps")
    op.drop_table("runs")

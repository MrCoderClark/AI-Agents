"""Store the result of running an eval suite.

Revision ID: 0007_eval_runs
Revises: 0006_eval_cases
Create Date: 2026-11-30

Each suite run scores every case. The suite page shows the newest run.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_eval_runs"
down_revision: str | Sequence[str] | None = "0006_eval_cases"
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
        "eval_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("suite_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["suite_id"], ["eval_suites.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "eval_results",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("eval_run_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("actual", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["eval_run_id"], ["eval_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["case_id"], ["eval_cases.id"], ondelete="CASCADE"),
    )
    op.execute(
        "CREATE INDEX ix_eval_runs_suite_finished "
        "ON eval_runs (suite_id, finished_at DESC, id DESC)"
    )
    op.execute("CREATE INDEX ix_eval_results_run ON eval_results (eval_run_id)")
    for table, prefix in (("eval_runs", "eval_run"), ("eval_results", "eval_result")):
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
    for prefix, table in (("eval_result", "eval_results"), ("eval_run", "eval_runs")):
        for command in ("select", "insert", "update", "delete"):
            op.execute(f"DROP POLICY IF EXISTS {prefix}_{command} ON {table}")
    op.execute("DROP INDEX IF EXISTS ix_eval_results_run")
    op.execute("DROP INDEX IF EXISTS ix_eval_runs_suite_finished")
    op.drop_table("eval_results")
    op.drop_table("eval_runs")

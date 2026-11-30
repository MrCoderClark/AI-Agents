"""Store one eval suite and its cases per agent.

Revision ID: 0006_eval_cases
Revises: 0005_run_step_output
Create Date: 2026-11-28

Cases are saved inputs and expected outputs. This revision does not run them.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_eval_cases"
down_revision: str | Sequence[str] | None = "0005_run_step_output"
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
        "eval_suites",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("threshold", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("agent_id", name="uq_eval_suites_agent_id"),
    )
    op.create_table(
        "eval_cases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("suite_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("expected", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "tags",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["suite_id"], ["eval_suites.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], ondelete="CASCADE"
        ),
    )
    op.execute(
        "CREATE INDEX ix_eval_cases_suite_created "
        "ON eval_cases (suite_id, created_at, id)"
    )
    for table, prefix in (("eval_suites", "eval_suite"), ("eval_cases", "eval_case")):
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
    for prefix, table in (("eval_case", "eval_cases"), ("eval_suite", "eval_suites")):
        for command in ("select", "insert", "update", "delete"):
            op.execute(f"DROP POLICY IF EXISTS {prefix}_{command} ON {table}")
    op.execute("DROP INDEX IF EXISTS ix_eval_cases_suite_created")
    op.drop_table("eval_cases")
    op.drop_table("eval_suites")

"""Store the output of a sandbox step.

Revision ID: 0005_run_step_output
Revises: 0004_runs
Create Date: 2026-11-28

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_run_step_output"
down_revision: str | Sequence[str] | None = "0004_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("run_steps", sa.Column("stdout", sa.Text(), nullable=True))
    op.add_column("run_steps", sa.Column("stderr", sa.Text(), nullable=True))
    op.add_column("run_steps", sa.Column("exit_code", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("run_steps", "exit_code")
    op.drop_column("run_steps", "stderr")
    op.drop_column("run_steps", "stdout")

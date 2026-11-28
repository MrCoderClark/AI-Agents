"""Add the draft graph on an agent.

Revision ID: 0003_agent_draft_graph
Revises: 0002_agents
Create Date: 2026-11-25

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_agent_draft_graph"
down_revision: str | Sequence[str] | None = "0002_agents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column(
            "draft_graph",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("agents", "draft_graph")

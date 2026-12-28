"""Keep temporary objects out of chat worker function lookup.

Revision ID: 0005_harden_chat_functions
Revises: 0004_chat_event_retention
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_harden_chat_functions"
down_revision: str | None = "0004_chat_event_retention"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for name in ("chat_claim_run", "chat_fail_abandoned", "chat_purge_events"):
        op.execute(f"ALTER FUNCTION {name}() SET search_path = public, pg_temp")


def downgrade() -> None:
    for name in ("chat_claim_run", "chat_fail_abandoned", "chat_purge_events"):
        op.execute(f"ALTER FUNCTION {name}() SET search_path = public")

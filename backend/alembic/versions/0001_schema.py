"""0001: all tables, rules, functions and views of ShopPilot database version 1.3 (no data).

The SQL itself is in db/sql/0001_schema.sql (the same SQL that passed all 69 tests).
"""
from alembic import op

from app.db import ROOT, run_sql_file

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file(op.get_bind(), ROOT / "db" / "sql" / "0001_schema.sql")


def downgrade() -> None:
    raise NotImplementedError("Going back would delete every table and all data. "
                              "To start again on your OWN computer, drop and create the database instead.")

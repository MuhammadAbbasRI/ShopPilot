"""0003: ten new categories for small electronics (charger, data cable, wire ...), from Abbas's catalogue."""
from alembic import op

from app.db import ROOT, run_sql_file

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

NAMES = ("Charger", "Data Cable", "Audio", "Power Bank", "Lighting", "Switch & Socket",
         "Extension Board", "Electric Wire", "Battery", "UPS & Inverter")


def upgrade() -> None:
    run_sql_file(op.get_bind(), ROOT / "db" / "sql" / "0003_new_categories.sql")


def downgrade() -> None:
    names = ", ".join("'" + n + "'" for n in NAMES)
    op.execute(f"DELETE FROM categories WHERE name IN ({names})")

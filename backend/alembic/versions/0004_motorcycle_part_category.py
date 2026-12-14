"""0004: a category for motorcycle spare parts (used by docs/catalogue/bike_parts_catalogue.csv)."""
from alembic import op

from app.db import ROOT, run_sql_file

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file(op.get_bind(), ROOT / "db" / "sql" / "0004_motorcycle_part_category.sql")


def downgrade() -> None:
    op.execute("DELETE FROM categories WHERE name = 'Motorcycle Part'")

"""0002: data every shop needs: the product categories (with spec types) and Meta's WhatsApp prices."""
from alembic import op

from app.db import ROOT, run_sql_file

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file(op.get_bind(), ROOT / "db" / "sql" / "0002_reference_data.sql")


def downgrade() -> None:
    op.execute("DELETE FROM whatsapp_rates")
    op.execute("DELETE FROM categories")

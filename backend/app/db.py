"""Database connection.

Every request gets its own connection inside ONE transaction:
if anything fails, nothing is saved (rollback); if all goes well, everything is saved (commit).
Times come back in Pakistan time (+05:00), as in the API list.
"""
from pathlib import Path
from sqlalchemy import create_engine

from .config import settings

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,                                   # reconnect if the server restarted
    connect_args={"options": "-c timezone=Asia/Karachi"},
)

ROOT = Path(__file__).resolve().parent.parent           # the backend folder


def get_conn():
    """FastAPI dependency: one connection + one transaction per request."""
    with engine.begin() as conn:
        yield conn


def run_sql_file(sa_connection, path: Path) -> None:
    """Run a whole .sql file (many statements, functions with $$ ... $$) on this connection.

    We give the text straight to psycopg with no parameters, so ':' and '%' in the SQL are not
    mistaken for placeholders, and many statements in one file are allowed.
    """
    sql = Path(path).read_text(encoding="utf-8")
    raw = sa_connection.connection.driver_connection      # the psycopg connection underneath
    with raw.cursor() as cur:
        cur.execute(sql)

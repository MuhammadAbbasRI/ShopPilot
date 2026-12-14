"""Settings come from environment variables or the .env file (never from the code).
The .env file sits in the repo root (the same file the server and the bot use). A .env inside
backend/ also works, and wins if both have the same setting."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BACKEND.parent / ".env", BACKEND / ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/shoppilot_dev"
    jwt_secret: str                      # required: the app refuses to start without it
    jwt_expire_seconds: int = 7 * 24 * 3600   # 7 days, as in the API list (expires_in 604800)
    cors_origins: str = "http://localhost:5173"
    demo_password: str = "demo-password"
    app_version: str = "0.4.0"           # same as the API list version

    # Week 4 (Payments and jobs). All optional: without them the jobs still work, nothing is sent.
    jobs_secret: str = ""                # lets the timer (GitHub Actions) start jobs: POST /api/v1/jobs/{name}
    wa_access_token: str = ""            # same WhatsApp settings as Sarab's bot (sending the weekly summary)
    wa_phone_number_id: str = ""
    wa_graph_version: str = "v25.0"
    weekly_summary_template: str = "weekly_summary"   # Sarab's template name in bot/messages.py
    weekly_summary_language: str = "ur"

    @property
    def cors_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]


settings = Settings()

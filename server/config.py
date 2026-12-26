"""Settings, all from the environment. Nothing secret has a default."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlsplit

PREFIX = "/guitar-tracker"          # where the app lives on affectionatealien.ai
PRODUCT = "guitartracker"           # the tag on every Stripe object we create


def _list(name: str) -> list[str]:
    return [x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()]


@dataclass(frozen=True)
class Settings:
    # Public address of the app, no trailing slash. Links in emails, the
    # Google redirect and Stripe's return pages are built from it.
    base_url: str = field(default_factory=lambda: os.environ.get(
        "BASE_URL", "http://localhost:8080" + PREFIX).rstrip("/"))
    database_url: str = field(default_factory=lambda: os.environ.get(
        "DATABASE_URL", "sqlite:///./guitartracker-dev.db"))
    session_secret: str = field(default_factory=lambda: os.environ.get("SESSION_SECRET", ""))
    google_client_id: str = field(default_factory=lambda: os.environ.get("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = field(default_factory=lambda: os.environ.get("GOOGLE_CLIENT_SECRET", ""))
    resend_api_key: str = field(default_factory=lambda: os.environ.get("RESEND_API_KEY", ""))
    mail_from: str = field(default_factory=lambda: os.environ.get("MAIL_FROM", ""))
    stripe_secret_key: str = field(default_factory=lambda: os.environ.get("STRIPE_SECRET_KEY", ""))
    stripe_price_monthly: str = field(default_factory=lambda: os.environ.get("STRIPE_PRICE_MONTHLY", ""))
    stripe_webhook_secret: str = field(default_factory=lambda: os.environ.get("STRIPE_WEBHOOK_SECRET", ""))
    # Accounts that never pay: the owner. Comma-separated emails.
    owner_emails: list[str] = field(default_factory=lambda: _list("OWNER_EMAILS"))
    # Extra origins allowed to send writes (the service's own Railway address).
    extra_origins: list[str] = field(default_factory=lambda: _list("EXTRA_ORIGINS"))
    trial_days: int = field(default_factory=lambda: int(os.environ.get("TRIAL_DAYS", "14")))
    grace_days: int = field(default_factory=lambda: int(os.environ.get("GRACE_DAYS", "7")))
    max_sheet_bytes: int = field(default_factory=lambda: int(os.environ.get("MAX_SHEET_BYTES", str(25 * 1024 * 1024))))

    @property
    def secure_cookies(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def origin(self) -> str:
        u = urlsplit(self.base_url)
        return f"{u.scheme}://{u.netloc}"

    @property
    def stripe_live(self) -> bool:
        return self.stripe_secret_key.startswith(("sk_live_", "rk_live_"))


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.session_secret:
        if s.secure_cookies:
            raise RuntimeError("SESSION_SECRET must be set in production")
        object.__setattr__(s, "session_secret", "dev-only-not-secret")
    return s

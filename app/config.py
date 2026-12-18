"""Application configuration loaded from environment variables."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Must run before the class body reads os.environ below.
load_dotenv(BASE_DIR / ".env")


class Config:
    # Empty = generate a random key on first start and keep it in instance/secret_key.
    # Placeholder or short values are refused at startup (see app/__init__.py).
    SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'timesheets.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_TIME_LIMIT = None
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Set to 1 when served over HTTPS (recommended in production).
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 12  # 12 h

    # Company settings
    COMPANY_NAME = os.environ.get("COMPANY_NAME", "My company")
    COUNTRY_HOLIDAYS = os.environ.get("COUNTRY_HOLIDAYS", "SK")  # ISO code for `holidays`
    DEFAULT_VACATION_DAYS = int(os.environ.get("DEFAULT_VACATION_DAYS", "20"))
    # Day of the following month (1-28) after which employees can no longer add, change
    # or delete entries of a month. 0 = months are never closed. Administrators are
    # not restricted.
    TIMESHEET_LOCK_DAY = int(os.environ.get("TIMESHEET_LOCK_DAY", "0"))

    # Optional SMTP for e-mail notifications. If MAIL_SERVER is empty, notifications
    # are stored in the in-app inbox only.
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "1") == "1"
    MAIL_FROM = os.environ.get("MAIL_FROM", "timesheets@example.com")


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SECRET_KEY = "test"

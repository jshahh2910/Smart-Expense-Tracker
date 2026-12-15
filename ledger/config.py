"""Settings, all from environment variables (see deploy/.env.example for every one of them).

Nothing here has a default that is unsafe in production: when LEDGER_ENV=production, a missing
secret key or an http:// app address stops the server at start-up instead of running insecurely.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _list(value: str | None) -> tuple[str, ...]:
    return tuple(v.strip() for v in (value or "").split(",") if v.strip())


@dataclass(frozen=True)
class Settings:
    env: str                          # development | production | test
    database_url: str
    app_url: str                      # where the web app lives; links in emails point here
    api_origins: tuple[str, ...]      # browser origins allowed to call the API (dev: the Expo web server)
    secret_key: str                   # encrypts two-factor secrets; keep it secret and backed up
    data_dir: Path
    outbox_dir: Path                  # emails go here when no SMTP server is configured
    receipts_dir: Path
    backup_dir: Path
    backup_keep_days: int
    backup_copy_command: str          # optional: copies each backup off the machine, {file} is replaced
    log_dir: Path
    log_level: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    smtp_starttls: bool
    feedback_email: str               # optional: feedback is also emailed here
    pwned_check: bool                 # check new passwords against known breaches (k-anonymity)
    trusted_proxies: tuple[str, ...]  # addresses of the web server in front, whose X-Forwarded-For is believed
    turnstile_secret: str             # optional CAPTCHA after repeated failed sign-ins (web)
    google_client_ids: tuple[str, ...]
    apple_client_ids: tuple[str, ...]
    default_tz: str
    require_verification: bool
    fx_url: str                       # exchange rates for expenses in other currencies
    auto_migrate: bool
    resend_api_key: str               # optional: send email through Resend's API instead of SMTP
    sentry_dsn: str                   # optional: report errors to Sentry (no personal data is sent)
    posthog_key: str                  # optional: product analytics in PostHog (events only, never amounts)
    posthog_host: str

    @property
    def cookie_secure(self) -> bool:
        return self.app_url.startswith("https://")

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host)


def database_url(url: str) -> str:
    """Accepts the URL as Supabase (or any Postgres host) gives it: postgres://... becomes the psycopg
    driver URL, and remote databases require an encrypted connection."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    if url.startswith("postgresql") and "sslmode=" not in url and not any(
            h in url for h in ("@localhost", "@127.0.0.1", "@db:", "@postgres:")):
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def _secret_key(data_dir: Path, env: str) -> str:
    key = os.environ.get("LEDGER_SECRET_KEY", "")
    if key:
        return key
    if env == "production":
        raise RuntimeError("Set LEDGER_SECRET_KEY: it encrypts two-factor secrets and must not change.")
    # Development: one key per machine, kept next to the data so restarts can still read old secrets.
    path = data_dir / "secret_key"
    if path.exists():
        return path.read_text().strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(48)
    path.write_text(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def load_dotenv(path: Path | None = None) -> None:
    """Read KEY=value lines from .env into the environment. A variable that's already set wins, so a
    host's own settings (Render, Docker, the command line) always override the file. Tests skip it."""
    path = path or Path(os.environ.get("LEDGER_ENV_FILE", ROOT / ".env"))
    if os.environ.get("LEDGER_ENV") == "test" or not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = value.strip()
        if value[:1] in ("'", '"') and value.count(value[0]) >= 2:
            value = value[1:value.index(value[0], 1)]       # quoted: taken as written, # included
        else:
            value = value.split(" #", 1)[0].strip()         # unquoted: a trailing " # comment" is dropped
        if key and key not in os.environ:
            os.environ[key] = value


def load() -> Settings:
    load_dotenv()
    env = os.environ.get("LEDGER_ENV", "development")
    data_dir = Path(os.environ.get("LEDGER_DATA_DIR", ROOT / "data"))
    app_url = os.environ.get("LEDGER_APP_URL", "http://localhost:8081").rstrip("/")
    if env == "production" and not app_url.startswith("https://"):
        raise RuntimeError("LEDGER_APP_URL must be an https:// address in production.")
    s = Settings(
        env=env,
        database_url=database_url(os.environ.get("DATABASE_URL", f"sqlite:///{data_dir / 'ledger_v2.db'}")),
        app_url=app_url,
        api_origins=_list(os.environ.get("LEDGER_API_ORIGINS")) or (
            () if env == "production" else ("http://localhost:8081", "http://127.0.0.1:8081")),
        secret_key=_secret_key(data_dir, env),
        data_dir=data_dir,
        outbox_dir=Path(os.environ.get("LEDGER_OUTBOX_DIR", data_dir / "outbox")),
        receipts_dir=Path(os.environ.get("LEDGER_RECEIPTS_DIR", data_dir / "receipts")),
        backup_dir=Path(os.environ.get("LEDGER_BACKUP_DIR", data_dir / "backups")),
        backup_keep_days=int(os.environ.get("LEDGER_BACKUP_KEEP_DAYS", "30")),
        backup_copy_command=os.environ.get("LEDGER_BACKUP_COPY_COMMAND", ""),
        log_dir=Path(os.environ.get("LEDGER_LOG_DIR", data_dir / "logs")),
        log_level=os.environ.get("LEDGER_LOG_LEVEL", "INFO"),
        smtp_host=os.environ.get("LEDGER_SMTP_HOST", ""),
        smtp_port=int(os.environ.get("LEDGER_SMTP_PORT", "587")),
        smtp_user=os.environ.get("LEDGER_SMTP_USER", ""),
        smtp_password=os.environ.get("LEDGER_SMTP_PASSWORD", ""),
        smtp_from=os.environ.get("LEDGER_SMTP_FROM", "Ledger <no-reply@localhost>"),
        smtp_starttls=_bool(os.environ.get("LEDGER_SMTP_STARTTLS"), True),
        feedback_email=os.environ.get("LEDGER_FEEDBACK_EMAIL", ""),
        pwned_check=_bool(os.environ.get("LEDGER_PWNED_CHECK"), env != "test"),
        trusted_proxies=_list(os.environ.get("LEDGER_TRUSTED_PROXIES")),
        turnstile_secret=os.environ.get("LEDGER_TURNSTILE_SECRET", ""),
        google_client_ids=_list(os.environ.get("LEDGER_GOOGLE_CLIENT_IDS")),
        apple_client_ids=_list(os.environ.get("LEDGER_APPLE_CLIENT_IDS")),
        default_tz=os.environ.get("LEDGER_DEFAULT_TZ", "Asia/Kolkata"),
        require_verification=_bool(os.environ.get("LEDGER_REQUIRE_VERIFICATION"), True),
        fx_url=os.environ.get("LEDGER_FX_URL", "https://api.frankfurter.app"),
        auto_migrate=_bool(os.environ.get("LEDGER_AUTO_MIGRATE"), True),
        resend_api_key=os.environ.get("RESEND_API_KEY", ""),
        sentry_dsn=os.environ.get("SENTRY_DSN", ""),
        posthog_key=os.environ.get("POSTHOG_KEY", ""),
        posthog_host=os.environ.get("POSTHOG_HOST", "https://eu.i.posthog.com"),
    )
    return s


_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = load()
    return _settings


def configure(**overrides) -> Settings:
    """Replace settings (tests, scripts). Returns the new settings."""
    global _settings
    _settings = replace(settings(), **overrides)
    return _settings

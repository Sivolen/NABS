import os
from datetime import timedelta

from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_compress import Compress
from flask_wtf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

import config as _config
from config import release_options, BEHIND_PROXY
from app.modules.logger import setup_logging

# getattr: an old config.py without the option gets the clear message below
# instead of an ImportError
CREDENTIALS_ENCRYPTION_KEY = getattr(_config, "CREDENTIALS_ENCRYPTION_KEY", "")

__version__ = "2.12.0"
__ui__ = "2.12.0"
__version_date__ = "2026-12-28"
__author__ = "Gridnev Anton"
__description__ = "NABS"
__license__ = "MIT"
__url__ = "https://github.com/Sivolen/NABS"


# Init logging
logger = setup_logging(log_level="INFO")

# Init flask app
app = Flask(__name__)

# ProxyFix - только если за прокси
if BEHIND_PROXY:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

Compress(app)

# Загружаем конфиг
app.config.from_object(f"app.configuration.{release_options}")

# ✅ Применяем время жизни сессии из config.py (8 часов по умолчанию)
permanent_lifetime = app.config.get("PERMANENT_SESSION_LIFETIME", 28800)
app.permanent_session_lifetime = timedelta(seconds=permanent_lifetime)

if not app.config.get("SECRET_KEY") or len(app.config["SECRET_KEY"]) < 16:
    raise RuntimeError(
        "TOKEN is empty or too short (config.py). It's used as Flask's "
        "SECRET_KEY for sessions/CSRF - set it to a long random value "
        'before starting the app, e.g.: python -c "import secrets; '
        'print(secrets.token_urlsafe(32))"'
    )

if not CREDENTIALS_ENCRYPTION_KEY or len(CREDENTIALS_ENCRYPTION_KEY) < 16:
    raise RuntimeError(
        "CREDENTIALS_ENCRYPTION_KEY is missing, empty or too short (config.py). It "
        "encrypts saved device SSH passwords - set it to a long random "
        'value, distinct from TOKEN, e.g.: python -c "import secrets; '
        'print(secrets.token_urlsafe(32))". If passwords are already saved, put '
        "back the ORIGINAL key: a new key cannot decrypt them, and NABS never "
        "generates a key on its own."
    )

# CSRF Protection
csrf = CSRFProtect(app)

# Init DB
db = SQLAlchemy(app)
migrate = Migrate(app, db)

from app import models, routes
from app.modules.setup import ensure_default_admin

# Explicit exports: models and routes register database mappings and Flask endpoints.
__all__ = ["app", "db", "logger", "csrf", "migrate", "models", "routes"]

# Create default admin
if (
    os.environ.get("FLASK_ENV") != "testing"
    and os.getenv("NABS_COMPONENT", "web") == "web"
):
    ensure_default_admin()

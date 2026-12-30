# Copy this file to app/config.py (ignored by git). Settings come from .env.
import os
from dotenv import load_dotenv

load_dotenv()

# Database configuration

DB_URL = os.getenv("DB_URL", "postgres://username:password@localhost:5432/podcaster")

# Tortoise ORM models
TORTOISE_ORM = {
    "connections": {"default": DB_URL},
    "apps": {
        "models": {
            "models": ["app.models", "aerich.models"],
            "default_connection": "default",
        },
    },
    # tortoise-orm >=1.0 flipped this default to True; the codebase stores/
    # compares naive datetime.now() values (tg_bot.py, app/services.py,
    # app/cli.py, app/utils/helpers.py), so keep the pre-1.0 behavior rather
    # than risk naive/aware datetime mismatches against the existing schema.
    "use_tz": False,
}

# Sanic configuration
SANIC_CONFIG = {
    "DEBUG": os.getenv("DEBUG", "False").lower() == "true",
    "HOST": os.getenv("DB_HOST", "0.0.0.0"),
    "PORT": int(os.getenv("DB_PORT", 8000)),
}

STATIC_URL = os.getenv("STATIC_URL", "")
TG_TOKEN = os.getenv("TG_TOKEN", False)
TG_CHANNEL = os.getenv("TG_CHANNEL", False)
if not TG_TOKEN:
    print("You need to provide TG token for telegram bot")

import os

import pytest

os.environ.update(
    TELEGRAM_BOT_TOKEN="test", TELEGRAM_WEBHOOK_SECRET="test-webhook-secret", CRON_SECRET="test-cron-secret-1",
    ORIGIN_SECRET="",
    AI_GATEWAY_API_KEY="", AI_GATEWAY_MODEL="",   # a key in your .env must never make the tests call the real gateway
    SUPABASE_URL="http://localhost", SUPABASE_SECRET_KEY="test",
)

from app.config import Settings  # noqa: E402

Settings.model_config["env_file"] = None  # never the real keys on this computer: a test would call the real services


@pytest.fixture(autouse=True)
def _new_minute():
    """Every test starts with no messages counted and a clean auth cache."""
    from app.services import limits, supabase
    limits.forget_messages()
    supabase.clear_auth_cache()

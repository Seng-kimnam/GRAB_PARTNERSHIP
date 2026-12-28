"""All settings come from .env or Render. The app does not start if a required one is missing."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    telegram_bot_token: str = Field(min_length=1)
    telegram_webhook_secret: str = Field(min_length=16)
    telegram_staff_group_id: int = 0

    supabase_url: str = Field(min_length=1)
    supabase_secret_key: str = Field(min_length=1)

    cron_secret: str = Field(min_length=16)
    # Cloudflare adds this to every request (D-63). Empty turns the check off, for your own computer
    origin_secret: str = ""
    frontend_url: str = "http://localhost:3000"
    # "production" hides /docs, /redoc and /openapi.json
    environment: str = "development"

    # LIMIT: how many messages and button taps one organizer can send the bot in a minute.
    # 20 while we test, 5 later (D-64). To change it: ORGANIZER_MESSAGES_PER_MINUTE in Render, or the number here
    organizer_messages_per_minute: int = Field(default=20, ge=1)

    # needed later, by the person who builds that part
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""  # Jev, for the advice. Also Qwen, for typed questions, when ai_gateway_api_key is empty
    ai_gateway_api_key: str = ""  # Qwen while we test (D-65). Never on Render
    ai_gateway_model: str = "alibaba/qwen4-35b-a3b"  # the model name on Vercel AI Gateway
    tavily_api_key: str = ""  # the online check. Free plan, never add a card


@lru_cache
def settings() -> Settings:
    return Settings()

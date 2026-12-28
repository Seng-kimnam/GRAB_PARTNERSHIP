"""All settings come from .env or Render. The app does not start if a required one is missing."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")  # an empty line means the default below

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
    openrouter_api_key: str = ""  # Jev, for the advice
    # Vercel AI Gateway, only for the Telegram and Messenger chat (D-68). Without the key, the chat has no AI
    ai_gateway_api_key: str = ""
    ai_gateway_model: str = "alibaba/qwen4-35b-a3b"  # the model id from vercel.com/ai-gateway/models
    tavily_api_key: str = ""  # the online check. Free plan, never add a card

    # Facebook Messenger (D-66). Empty turns Messenger off
    messenger_verify_token: str = ""  # you choose it, and type the same text in the Meta app
    messenger_app_secret: str = ""    # Meta app > Settings > Basic. Checks that Meta sent the message
    messenger_page_token: str = ""    # Meta app > Messenger > page access token
    messenger_graph_version: str = "v23.0"

    # Email (D-66). Empty email_address turns email off
    email_address: str = ""
    email_allowed_senders: str = ""  # with commas between. Empty means everyone
    email_password: str = ""          # an app password, never the normal one
    email_imap_host: str = "imap.gmail.com"
    email_smtp_host: str = "smtp.gmail.com"
    email_smtp_port: int = 465
    # Replies go through Brevo's web API, because Render blocks mail ports. Empty uses SMTP, only on your computer
    brevo_api_key: str = ""
    email_sender_name: str = "Event Partner"


@lru_cache
def settings() -> Settings:
    return Settings()

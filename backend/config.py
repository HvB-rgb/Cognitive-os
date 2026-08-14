from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # App
    app_name: str = "Cognitive API"
    environment: str = "development"

    # Telegram — optional because only workers/telegram_worker.py actually
    # needs it. When this was required, every entry point that imports the
    # settings chain (the FastAPI service, backfill scripts, tests) refused
    # to start without a token it never reads. The worker asserts it at its
    # own startup instead, so the fail-fast lives where the dependency is.
    telegram_bot_token: str | None = None

    # AI — Groq (free) primary, OpenAI fallback later
    groq_api_key: str | None = None
    openai_api_key: str | None = None

    # Vision model for reel frame description. Overridable because the
    # previously hardcoded llama-4-scout was withdrawn from the account and the
    # only symptom was reels quietly losing their visual content. See
    # services/vision.py for the current default.
    vision_model: str | None = None

    # Supabase — matches his .env.example exactly
    supabase_url: str | None = None
    supabase_key: str | None = None          # ← was supabase_service_key

    # Backend URL — used by the Telegram worker to reach the FastAPI service
    backend_url: str = "http://127.0.0.1:8000"

    # Security — Fernet key for reversible encryption of stored secrets (e.g. website passwords)
    encryption_key: str | None = None

    # Instagram Messaging webhook (capture-by-DM experiment).
    # verify_token is any string you choose — Meta echoes it back during the
    # subscription handshake to prove you own the endpoint.
    # app_secret signs every delivery; without it we cannot tell a real Meta
    # POST from anyone who guessed the URL.
    instagram_verify_token: str | None = None
    # The "Instagram API with Instagram login" setup issues its OWN app secret,
    # separate from the Facebook app secret under App settings > Basic. Which
    # one signs webhook deliveries is not clearly documented, so both are
    # accepted and the verifier tries each. Cheaper than a failed test run
    # where every delivery 403s and the cause is invisible.
    instagram_app_secret: str | None = None
    instagram_ig_app_secret: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
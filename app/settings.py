"""Application configuration from environment."""

from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings loaded from env and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # A validation error is logged at startup, and its input would include the API keys.
        hide_input_in_errors=True,
    )

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    default_model: str = "gpt-4.1"
    wrap_up_model: str = "gpt-5.6-luna"
    max_input_chars: int = 32_000
    max_output_tokens: int = 4_096
    request_timeout_s: int = 60
    max_retries: int = 2
    retry_backoff_s: float = 1.0
    default_prompt_slug: str = "default"
    # The platform default: the Tutor Engine of a Learner whose invite link names none. Scripted
    # until the Agent Tutor exists.
    default_tutor_engine: Literal["scripted", "agent"] = "scripted"
    # Sync SQLAlchemy engine; we offload DB work to worker threads.
    database_url: str = "sqlite:///./data/chat.db"

    # History capping to prevent context overflow and cost explosion
    # For gpt-4.1 (1M context), these are conservative limits
    max_history_turns: int = 20  # Max turns to include (10 back-and-forth exchanges)
    max_history_tokens: int = 100_000  # Max tokens in history (~75% of 128K context)

    prompts_dir: str = "./prompts"
    sections_dir: str = "./sections"

    # Usage ceilings — starting point for a handful of supervised pilot learners,
    # tuned after test traffic. Overridable via a Fly secret without a code change.
    session_spend_cap_usd: float = 0.50
    daily_user_spend_cap_usd: float = 1.00
    daily_platform_spend_cap_usd: float = 5.00

    # Static bearer token for admin-only routes. An unset token must never mean
    # "open" — require_admin() fails closed (401) when this is empty.
    admin_token: str = ""

    # "fake" answers from files instead of calling a provider, for `make e2e` only.
    llm_adapter: Literal["live", "fake"] = "live"
    llm_fake_replies_dir: str = "./e2e/replies"
    # Fly sets this itself on every machine, so the check below needs no config of ours.
    fly_app_name: str = ""

    @model_validator(mode="after")
    def _refuse_fake_llm_on_fly(self) -> "Settings":
        if self.llm_adapter == "fake" and self.fly_app_name:
            raise ValueError(
                f"LLM_ADAPTER=fake is for local and CI browser tests, never a deployed app "
                f"(FLY_APP_NAME={self.fly_app_name}). Unset LLM_ADAPTER."
            )
        return self

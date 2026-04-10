"""Configuration module — loads settings from .env file."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root
_env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_env_path)


@dataclass
class Config:
    """Bot configuration loaded from environment variables."""

    # Telegram
    telegram_token: str = field(
        default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "")
    )

    # LLM
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    llm_base_url: str = field(
        default_factory=lambda: os.getenv(
            "LLM_BASE_URL", "https://api.openai.com/v1"
        )
    )
    llm_model: str = field(
        default_factory=lambda: os.getenv("LLM_MODEL", "gpt-4o")
    )

    # Rendering
    dpi: int = field(
        default_factory=lambda: int(os.getenv("RENDER_DPI", "200"))
    )
    font_size: int = field(
        default_factory=lambda: int(os.getenv("RENDER_FONT_SIZE", "14"))
    )

    # Misc
    max_code_retries: int = field(
        default_factory=lambda: int(os.getenv("MAX_CODE_RETRIES", "3"))
    )
    log_level: str = field(
        default_factory=lambda: os.getenv("LOG_LEVEL", "INFO")
    )

    def validate(self) -> list[str]:
        """Return list of missing required settings."""
        errors: list[str] = []
        if not self.telegram_token:
            errors.append("TELEGRAM_BOT_TOKEN is not set")
        if not self.llm_api_key:
            errors.append("LLM_API_KEY is not set")
        return errors


config = Config()

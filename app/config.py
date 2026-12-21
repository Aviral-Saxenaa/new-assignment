"""Typed environment configuration for the Proposal Copilot backend."""

from __future__ import annotations

from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Server
    app_env: str = Field(default="development")
    app_host: str = Field(default="0.0.0.0")
    app_port: int = Field(default=8000)
    log_level: str = Field(default="INFO")

    # LLM (Groq primary; optional xAI Grok compatible)
    llm_provider: str = Field(default="groq")
    groq_api_key: str = Field(default="")
    groq_model: str = Field(default="llama-3.3-70b-versatile")
    xai_api_key: str = Field(default="")
    xai_model: str = Field(default="grok-3-mini")
    xai_base_url: str = Field(default="https://api.x.ai/v1")
    chroma_embedding_model: str = Field(default="all-MiniLM-L6-v2")

    # Persistence & RAG
    sqlite_db_path: Path = Field(default=BASE_DIR / "storage" / "state.db")
    chroma_persist_dir: Path = Field(default=BASE_DIR / "storage" / "chroma")
    chroma_collection_name: str = Field(default="empowrd_knowledge_base")
    generated_docs_dir: Path = Field(default=BASE_DIR / "storage" / "generated_docs")
    data_dir: Path = Field(default=BASE_DIR / "data")

    # Slack SDK
    slack_bot_token: str = Field(default="")
    slack_app_token: str = Field(default="")
    slack_signing_secret: str = Field(default="")
    slack_default_channel_id: str = Field(default="")
    slack_enable_socket_mode: bool = Field(default=False)

    def ensure_directories(self) -> None:
        """Create local persistence and output directories if missing."""
        self.sqlite_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.chroma_persist_dir.mkdir(parents=True, exist_ok=True)
        self.generated_docs_dir.mkdir(parents=True, exist_ok=True)

    @property
    def slack_configured(self) -> bool:
        return bool(self.slack_bot_token and self.slack_bot_token.startswith("xoxb-"))

    @property
    def llm_configured(self) -> bool:
        provider = self.llm_provider.lower()
        if provider == "xai":
            return bool(self.xai_api_key)
        return bool(self.groq_api_key)


settings = Settings()

from functools import lru_cache
from pathlib import Path
from typing import Set

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = Field(default="", alias="BOT_TOKEN")
    bot_username: str = Field(default="Sochiqchiurgutbot", alias="BOT_USERNAME")
    admin_ids_raw: str = Field(default="", alias="ADMIN_IDS")
    allowed_admin_usernames_raw: str = Field(
        default="irw77,ir0100,abdurohman_007,ahmadxon022",
        alias="ALLOWED_ADMIN_USERNAMES",
    )
    admin_password: str = Field(default="", alias="ADMIN_PASSWORD")
    admin_card_number: str = Field(default="", alias="ADMIN_CARD_NUMBER")
    admin_card_holder: str = Field(default="Sochiqchi Urgut", alias="ADMIN_CARD_HOLDER")
    webapp_url: str = Field(default="http://localhost:8000", alias="WEBAPP_URL")
    keep_alive: bool = Field(default=True, alias="KEEP_ALIVE")

    database_url: str = Field(
        default=f"sqlite:///{(BASE_DIR / 'sohiqchiurgut.db').as_posix()}",
        alias="DATABASE_URL",
    )

    upload_dir: str = Field(default="uploads", alias="UPLOAD_DIR")
    max_upload_mb: int = Field(default=10, alias="MAX_UPLOAD_MB")

    app_host: str = Field(default="0.0.0.0", alias="APP_HOST")
    app_port: int = Field(default=8000, alias="APP_PORT")

    dev_auth_bypass: bool = Field(default=False, alias="DEV_AUTH_BYPASS")
    dev_user_id: int = Field(default=123456789, alias="DEV_USER_ID")
    dev_user_first_name: str = Field(default="Test", alias="DEV_USER_FIRST_NAME")
    dev_user_last_name: str = Field(default="Admin", alias="DEV_USER_LAST_NAME")
    dev_user_username: str = Field(default="test_user", alias="DEV_USER_USERNAME")

    run_bot: bool = Field(default=True, alias="RUN_BOT")
    seed_demo_data: bool = Field(default=False, alias="SEED_DEMO_DATA")

    init_data_max_age_seconds: int = 86400  # 24 hours

    @property
    def admin_ids(self) -> Set[int]:
        ids: Set[int] = set()
        for raw in self.admin_ids_raw.split(","):
            raw = raw.strip()
            if not raw:
                continue
            try:
                ids.add(int(raw))
            except ValueError:
                continue
        return ids

    @property
    def allowed_admin_usernames(self) -> Set[str]:
        names: Set[str] = set()
        for raw in self.allowed_admin_usernames_raw.split(","):
            cleaned = raw.strip().lstrip("@").lower()
            if cleaned:
                names.add(cleaned)
        return names

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_dir)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def webapp_path(self) -> Path:
        return BASE_DIR / "webapp"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()

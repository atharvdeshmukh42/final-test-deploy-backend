from functools import lru_cache
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEV_SECRET_PLACEHOLDER = "change-me-in-production"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="forbid", case_sensitive=False
    )

    ENV: Literal["development", "test", "production"] = "development"
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "sqlite:///./data/erp.db"

    JWT_SECRET_KEY: SecretStr = SecretStr(DEV_SECRET_PLACEHOLDER)
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    COOKIE_DOMAIN: str | None = None

    CORS_ORIGINS: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    TRUSTED_HOSTS: Annotated[list[str], NoDecode] = ["*"]

    # Where uploaded files (store item images, ...) are written and served from.
    UPLOAD_DIR: str = "uploads"

    # Upload guards. The largest legitimate legacy report is 54 KB.
    MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024
    MAX_UNCOMPRESSED_BYTES: int = 50 * 1024 * 1024
    MAX_ZIP_ENTRIES: int = 100
    MAX_COMPRESSION_RATIO: int = 100
    MAX_IMPORT_ROWS: int = 5000
    MAX_IMPORT_COLS: int = 100

    RATE_LIMIT_LOGIN: str = "5/minute"
    RATE_LIMIT_IMPORT: str = "5/hour"
    RATE_LIMIT_MUTATION: str = "120/minute"
    RATE_LIMIT_READ: str = "300/minute"
    LOGIN_MAX_FAILURES: int = 10
    LOGIN_LOCKOUT_MINUTES: int = 15

    BOOTSTRAP_ADMIN_USERNAME: str | None = None
    BOOTSTRAP_ADMIN_PASSWORD: SecretStr | None = None
    ALLOW_BOOTSTRAP: bool = False

    @field_validator("CORS_ORIGINS", "TRUSTED_HOSTS", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @model_validator(mode="after")
    def _enforce_production_hardening(self) -> "Settings":
        if self.ENV != "production":
            return self

        secret = self.JWT_SECRET_KEY.get_secret_value()
        if secret == DEV_SECRET_PLACEHOLDER or len(secret) < 32:
            raise ValueError(
                "JWT_SECRET_KEY must be set to a unique value of at least 32 characters "
                "when ENV=production."
            )
        if "*" in self.CORS_ORIGINS:
            raise ValueError(
                "CORS_ORIGINS cannot contain '*' because the API authenticates with cookies."
            )
        if not self.CORS_ORIGINS:
            raise ValueError("CORS_ORIGINS must be set when ENV=production.")
        if not self.COOKIE_SECURE:
            raise ValueError("COOKIE_SECURE must be true when ENV=production.")
        if "*" in self.TRUSTED_HOSTS:
            raise ValueError("TRUSTED_HOSTS must be an explicit list when ENV=production.")
        return self

    @property
    def is_production(self) -> bool:
        return self.ENV == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

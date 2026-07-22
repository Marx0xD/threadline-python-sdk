from pydantic import Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    service_name: str = Field(..., min_length=1)
    environment: str = Field(..., min_length=1)
    sidecar_url: HttpUrl
    timeout_seconds: float = Field(default=2.0, gt=0)
    enabled: bool = True
    project_key: str = Field(..., min_length=1)

    model_config = SettingsConfigDict(
        env_prefix="THREADLINE_",
        env_file=".env",
        extra="ignore",
    )

    @field_validator("service_name", "environment", "project_key")
    @classmethod
    def strip_and_validate_non_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

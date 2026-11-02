from pydantic import BaseModel, Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class RequestCaptureConfig(BaseModel):
    """Controls the request data recorded by HTTP integrations."""

    capture_headers: bool = True
    capture_cookies: bool = False
    capture_body: bool = False
    max_body_bytes: int = Field(default=64 * 1024, ge=1)
    max_value_chars: int = Field(default=4 * 1024, ge=1)
    max_traceback_chars: int = Field(default=32 * 1024, ge=1)
    additional_sensitive_fields: frozenset[str] = Field(default_factory=frozenset)
    additional_sensitive_headers: frozenset[str] = Field(default_factory=frozenset)


class Settings(BaseSettings):
    service_name: str = Field(..., min_length=1)
    environment: str = Field(..., min_length=1)
    sidecar_url: HttpUrl
    timeout_seconds: float = Field(default=2.0, gt=0)
    enabled: bool = True
    project_key: str = Field(..., min_length=1)
    request_capture: RequestCaptureConfig = Field(
        default_factory=RequestCaptureConfig
    )
    telemetry_queue_capacity: int = Field(default=1_000, ge=1)
    telemetry_shutdown_timeout_seconds: float = Field(default=5.0, gt=0)

    model_config = SettingsConfigDict(
        env_prefix="THREADLINE_",
        env_file=".env",
        env_nested_delimiter="__",
        extra="ignore",
    )

    @field_validator("service_name", "environment", "project_key")
    @classmethod
    def strip_and_validate_non_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

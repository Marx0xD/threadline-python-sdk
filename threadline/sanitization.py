from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .config import RequestCaptureConfig


REDACTED = "[REDACTED]"
TRUNCATED = "[TRUNCATED]"

_DEFAULT_SENSITIVE_FIELDS = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "auth",
        "authorization",
        "client_secret",
        "cookie",
        "cookies",
        "credential",
        "credentials",
        "csrf_token",
        "id_token",
        "password",
        "passwd",
        "private_key",
        "pwd",
        "refresh_token",
        "secret",
        "secret_key",
        "session",
        "session_id",
        "sessionid",
        "token",
    }
)

_DEFAULT_SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "proxy-authorization",
        "set-cookie",
        "x-api-key",
        "x-auth-token",
    }
)


def _normalize_name(value: str) -> str:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _matches_sensitive_name(name: str, sensitive_names: frozenset[str]) -> bool:
    normalized = _normalize_name(name)
    compact = normalized.replace("_", "")

    for sensitive_name in sensitive_names:
        sensitive = _normalize_name(sensitive_name)
        if (
            normalized == sensitive
            or normalized.startswith(f"{sensitive}_")
            or normalized.endswith(f"_{sensitive}")
            or compact == sensitive.replace("_", "")
        ):
            return True

    # These suffixes cover common names such as authToken and userPassword
    # without treating unrelated substrings as secrets.
    return compact.endswith(
        ("password", "passwd", "token", "secret", "apikey", "credential")
    )


class RequestSanitizer:
    def __init__(self, config: RequestCaptureConfig):
        self.config = config
        self.sensitive_fields = frozenset(
            {*_DEFAULT_SENSITIVE_FIELDS, *config.additional_sensitive_fields}
        )
        self.sensitive_headers = frozenset(
            {
                *(_normalize_name(name) for name in _DEFAULT_SENSITIVE_HEADERS),
                *(
                    _normalize_name(name)
                    for name in config.additional_sensitive_headers
                ),
            }
        )

    def is_sensitive_field(self, name: str) -> bool:
        return _matches_sensitive_name(name, self.sensitive_fields)

    def sanitize_body(self, value: Any) -> Any:
        return self._sanitize_value(value)

    def sanitize_params(self, params: Mapping[str, Any]) -> dict[str, Any]:
        return {
            str(key): (
                REDACTED
                if self.is_sensitive_field(str(key))
                else self._sanitize_value(value)
            )
            for key, value in params.items()
        }

    def sanitize_headers(self, headers: Mapping[str, Any]) -> dict[str, Any] | None:
        if not self.config.capture_headers:
            return None

        sanitized: dict[str, Any] = {}
        for key, value in headers.items():
            if (
                _normalize_name(str(key)) in self.sensitive_headers
                or self.is_sensitive_field(str(key))
            ):
                continue
            sanitized[str(key)] = self._sanitize_value(value)
        return sanitized

    def sanitize_cookies(self, cookies: Mapping[str, Any]) -> dict[str, Any] | None:
        if not self.config.capture_cookies:
            return None

        # Cookie values are credentials in practice. Capturing only their names
        # keeps the telemetry useful without disclosing session material.
        return {str(key): REDACTED for key in cookies}

    def sanitize_url(self, url: str) -> str:
        try:
            parsed = urlsplit(url)
            netloc = parsed.netloc.rsplit("@", 1)[-1]
            sanitized_query = []
            for key, value in parse_qsl(parsed.query, keep_blank_values=True):
                sanitized_query.append(
                    (
                        key,
                        REDACTED
                        if self.is_sensitive_field(key)
                        else self._truncate(value),
                    )
                )

            return self._truncate(
                urlunsplit(
                    (
                        parsed.scheme,
                        netloc,
                        parsed.path,
                        urlencode(sanitized_query, doseq=True),
                        "",
                    )
                )
            )
        except (TypeError, ValueError):
            # A malformed URL must not bypass sanitization.
            return REDACTED

    def _sanitize_value(self, value: Any) -> Any:
        if isinstance(value, Mapping):
            return {
                str(key): (
                    REDACTED
                    if self.is_sensitive_field(str(key))
                    else self._sanitize_value(item)
                )
                for key, item in value.items()
            }

        if isinstance(value, (list, tuple)):
            return [self._sanitize_value(item) for item in value]

        if isinstance(value, str):
            return self._truncate(value)

        return value

    def _truncate(self, value: str) -> str:
        max_chars = self.config.max_value_chars
        if len(value) <= max_chars:
            return value
        return f"{value[:max_chars]}{TRUNCATED}"

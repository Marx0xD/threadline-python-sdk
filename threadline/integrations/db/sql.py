from __future__ import annotations

import hashlib
import re
from typing import Any

from threadline.integrations.db.config import DatabaseTelemetryConfig
from threadline.integrations.db.models import DatabaseObservation, DatabaseOperation


_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"(--|#)[^\r\n]*")
_SINGLE_QUOTED_RE = re.compile(r"'(?:''|[^'])*'")
_DOUBLE_QUOTED_RE = re.compile(r'"(?:""|[^"])*"')
_DOLLAR_QUOTED_RE = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$.*?\$[A-Za-z_][A-Za-z0-9_]*\$", re.DOTALL)
_NUMERIC_LITERAL_RE = re.compile(r"(?<![\w.])-?\b\d+(?:\.\d+)?\b(?![\w.])")
_PARAMETER_RE = re.compile(
    r"(%\([A-Za-z_][A-Za-z0-9_]*\)s|:[A-Za-z_][A-Za-z0-9_]*|\$[0-9]+|\?)"
)
_WHITESPACE_RE = re.compile(r"\s+")
_LEADING_SQL_KEYWORD_RE = re.compile(r"^\s*([A-Za-z]+)", re.IGNORECASE)
_SQL_OPERATION_RE = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE)\b", re.IGNORECASE)
_TABLE_PATTERNS: dict[DatabaseOperation, re.Pattern[str]] = {
    DatabaseOperation.SELECT: re.compile(
        r"\bFROM\s+([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)?)",
        re.IGNORECASE,
    ),
    DatabaseOperation.INSERT: re.compile(
        r"\bINSERT\s+INTO\s+([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)?)",
        re.IGNORECASE,
    ),
    DatabaseOperation.UPDATE: re.compile(
        r"\bUPDATE\s+([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)?)",
        re.IGNORECASE,
    ),
    DatabaseOperation.DELETE: re.compile(
        r"\bDELETE\s+FROM\s+([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)?)",
        re.IGNORECASE,
    ),
}


def strip_sql_comments(statement: str) -> str:
    without_block_comments = _BLOCK_COMMENT_RE.sub(" ", statement)
    return _LINE_COMMENT_RE.sub(" ", without_block_comments)


def normalize_sql(statement: str) -> str:
    sql = strip_sql_comments(statement)
    sql = _DOLLAR_QUOTED_RE.sub("?", sql)
    sql = _SINGLE_QUOTED_RE.sub("?", sql)
    sql = _DOUBLE_QUOTED_RE.sub("?", sql)
    sql = _PARAMETER_RE.sub("?", sql)
    sql = _NUMERIC_LITERAL_RE.sub("?", sql)
    sql = _WHITESPACE_RE.sub(" ", sql)
    return sql.strip().rstrip(";")


def fingerprint_sql(statement: str) -> str:
    normalized = normalize_sql(statement).lower()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return digest[:16]


def get_sql_operation(statement: str) -> DatabaseOperation:
    sql = strip_sql_comments(statement).strip()
    match = _LEADING_SQL_KEYWORD_RE.match(sql)
    if match is None:
        return DatabaseOperation.OTHER

    keyword = match.group(1).upper()
    if keyword == "WITH":
        nested_match = _SQL_OPERATION_RE.search(sql)
        if nested_match is None:
            return DatabaseOperation.OTHER
        keyword = nested_match.group(1).upper()

    if keyword in DatabaseOperation.__members__:
        return DatabaseOperation[keyword]

    return DatabaseOperation.OTHER


def get_sql_table(statement: str, operation: DatabaseOperation | None = None) -> str | None:
    resolved_operation = operation or get_sql_operation(statement)
    pattern = _TABLE_PATTERNS.get(resolved_operation)
    if pattern is None:
        return None

    match = pattern.search(strip_sql_comments(statement))
    if match is None:
        return None

    return match.group(1)


def summarize_sql(statement: str, max_length: int = 500) -> str:
    summary = _WHITESPACE_RE.sub(" ", strip_sql_comments(statement)).strip()
    if len(summary) <= max_length:
        return summary

    return f"{summary[: max_length - 3]}..."


def count_sql_parameters(parameters: Any) -> int | None:
    if parameters is None:
        return None

    if isinstance(parameters, dict):
        return len(parameters)

    if isinstance(parameters, (str, bytes)):
        return 1

    try:
        return len(parameters)
    except TypeError:
        return 1


def build_sql_observation(
    *,
    statement: str,
    duration_ms: float,
    config: DatabaseTelemetryConfig | None = None,
    system: str | None = None,
    driver: str | None = None,
    parameters: Any = None,
    rowcount: int | None = None,
    executemany: bool = False,
    success: bool = True,
    error_type: str | None = None,
    error_message: str | None = None,
) -> DatabaseObservation:
    resolved_config = config or DatabaseTelemetryConfig()
    operation = get_sql_operation(statement)

    statement_normalized = None
    if resolved_config.capture_normalized_sql:
        statement_normalized = normalize_sql(statement)

    statement_summary = None
    if resolved_config.capture_statement_summary:
        statement_summary = summarize_sql(
            statement,
            max_length=resolved_config.statement_max_length,
        )

    table = None
    if resolved_config.capture_table_names:
        table = get_sql_table(statement, operation)

    return DatabaseObservation(
        system=system,
        driver=driver,
        operation=operation,
        table=table,
        fingerprint_id=fingerprint_sql(statement),
        statement_summary=statement_summary,
        statement_normalized=statement_normalized,
        duration_ms=duration_ms,
        success=success,
        error_type=error_type,
        error_message=error_message,
        rowcount=rowcount,
        executemany=executemany,
        parameter_count=count_sql_parameters(parameters),
    )

from __future__ import annotations


class OptionalDatabaseDependencyError(ImportError):
    """Raised when an optional database integration dependency is missing."""


def missing_optional_dependency_message(extra: str, package: str) -> str:
    return (
        f"{package} support requires optional dependencies. "
        f"Install them with: pip install threadline-sdk[{extra}]"
    )

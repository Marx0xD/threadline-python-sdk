from contextvars import ContextVar, Token


_current_correlation_id: ContextVar[str | None] = ContextVar(
    "threadline_correlation_id",
    default=None,
)

_current_flow_id: ContextVar[str | None] = ContextVar(
    "threadline_flow_id",
    default=None,
)
_current_parent_flow_id: ContextVar[str | None] = ContextVar(
    "threadline_parent_flow_id",
    default=None,
)
_current_operation_id: ContextVar[str | None] = ContextVar(
    "threadline_operation_id",
    default=None,
)
_current_parent_operation_id: ContextVar[str | None] = ContextVar(
    "threadline_parent_operation_id",
    default=None,
)


def get_operation_id() -> str | None:
    return _current_operation_id.get()


def set_operation_id(value: str | None) -> Token:
    return _current_operation_id.set(value)


def reset_operation_id(token: Token) -> None:
    _current_operation_id.reset(token)


def get_parent_operation_id() -> str | None:
    return _current_parent_operation_id.get()


def set_parent_operation_id(value: str | None) -> Token:
    return _current_parent_operation_id.set(value)


def reset_parent_operation_id(token: Token) -> None:
    _current_parent_operation_id.reset(token)


def get_parent_flow_id() -> str | None:
    return _current_parent_flow_id.get()


def set_parent_flow_id(value: str | None) -> Token:
    return _current_parent_flow_id.set(value)


def reset_parent_flow_id(token: Token) -> None:
    _current_parent_flow_id.reset(token)


def get_correlation_id() -> str | None:
    return _current_correlation_id.get()


def set_correlation_id(value: str) -> Token:
    return _current_correlation_id.set(value)


def reset_correlation_id(token: Token) -> None:
    _current_correlation_id.reset(token)


def get_flow_id() -> str | None:
    return _current_flow_id.get()


def set_flow_id(value: str) -> Token:
    return _current_flow_id.set(value)


def reset_flow_id(token: Token) -> None:
    _current_flow_id.reset(token)


def clear_context() -> None:
    _current_correlation_id.set(None)
    _current_flow_id.set(None)
    _current_parent_flow_id.set(None)
    _current_operation_id.set(None)
    _current_parent_operation_id.set(None)

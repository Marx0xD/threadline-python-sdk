from typing import Any

from fastapi import Request


def _get_field_schema(field: Any) -> dict[str, Any] | None:
    field_type = getattr(field, "type_", None)

    if field_type is None:
        field_info = getattr(field, "field_info", None)
        field_type = getattr(field_info, "annotation", None)

    if hasattr(field_type, "model_json_schema"):
        return field_type.model_json_schema()

    return None


def get_expected_body_schema(request: Request) -> dict[str, Any] | None:
    route = request.scope.get("route")
    print("Route:", route)
    if route is None or not hasattr(route, "dependant"):
        return None

    body_params = getattr(route.dependant, "body_params", None)
    print(body_params)
    if not body_params:
        return None

    field = body_params[0]
    return _get_field_schema(field)

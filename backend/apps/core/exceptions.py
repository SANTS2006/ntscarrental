"""Consistent API error envelope: {"error": {"code", "message", "details"}}."""
from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None
    data = response.data
    message = data.get("detail") if isinstance(data, dict) and "detail" in data else "Request failed."
    code = getattr(getattr(exc, "detail", None), "code", None) or exc.__class__.__name__.lower()
    details = data if not (isinstance(data, dict) and set(data) == {"detail"}) else None
    response.data = {"error": {"code": str(code), "message": str(message), "details": details}}
    return response

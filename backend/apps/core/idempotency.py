from rest_framework.exceptions import ValidationError

MAX_LENGTH = 64
CONFLICT = "This request was already used for something different. Check the list before trying again."


def key_from(request) -> str:
    """The Idempotency-Key header. Over-long keys are refused: cutting them short would merge different requests."""
    key = request.headers.get("Idempotency-Key", "").strip()
    if len(key) > MAX_LENGTH:
        raise ValidationError({"detail": f"Idempotency-Key must be at most {MAX_LENGTH} characters."})
    return key

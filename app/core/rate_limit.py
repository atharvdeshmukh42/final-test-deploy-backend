"""Rate limiting.

Limits are keyed by authenticated user where one exists, falling back to client
IP for anonymous endpoints such as login. State is in-process, so a multi-worker
deployment needs a shared `storage_uri` (Redis) to enforce limits globally.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.core.config import settings


def _identity(request: Request) -> str:
    token = request.cookies.get("erp_access")
    if token:
        # Keyed on the raw token to avoid a DB lookup on every request; it is
        # stable for the lifetime of a session.
        return f"session:{hash(token)}"
    return f"ip:{get_remote_address(request)}"


limiter = Limiter(
    key_func=_identity,
    default_limits=[],
    enabled=settings.ENV != "test",
    headers_enabled=True,
)

LOGIN_LIMIT = settings.RATE_LIMIT_LOGIN
IMPORT_LIMIT = settings.RATE_LIMIT_IMPORT
MUTATION_LIMIT = settings.RATE_LIMIT_MUTATION

"""Domain exceptions and the handlers that turn them into safe HTTP responses.

Handlers never echo internal exception text to the client: the detail is logged
server-side with a request id, and the client receives generic copy plus that id.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_request_id

logger = logging.getLogger(__name__)


class DomainError(Exception):
    status_code = status.HTTP_400_BAD_REQUEST
    message = "The request could not be processed."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class NotFoundError(DomainError):
    status_code = status.HTTP_404_NOT_FOUND
    message = "The requested resource was not found."


class ConflictError(DomainError):
    status_code = status.HTTP_409_CONFLICT
    message = "The request conflicts with the current state."


class InvalidPhaseError(DomainError):
    status_code = status.HTTP_400_BAD_REQUEST
    message = "This action is not allowed in the item's current phase."


class UploadTooLargeError(DomainError):
    status_code = 413
    message = "The uploaded file is too large."


class UnsupportedFileTypeError(DomainError):
    status_code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    message = "Only .xlsx spreadsheets are accepted."


class SpreadsheetParseError(DomainError):
    status_code = status.HTTP_400_BAD_REQUEST
    message = (
        "Could not read the uploaded spreadsheet. "
        "Check that it matches the expected template."
    )


class AuthenticationError(DomainError):
    status_code = status.HTTP_401_UNAUTHORIZED
    message = "Not authenticated."


class PermissionDeniedError(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    message = "You do not have permission to perform this action."


def _payload(message: str) -> dict[str, str]:
    body = {"detail": message}
    request_id = get_request_id()
    if request_id:
        body["request_id"] = request_id
    return body


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_payload(exc.message))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(
            status_code=exc.status_code, content=_payload(detail), headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Field locations and messages are safe; input values are not echoed back.
        errors = [
            {"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]}
            for e in exc.errors()
        ]
        body = _payload("The submitted data is invalid.")
        body["errors"] = errors  # type: ignore[assignment]
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=body)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled error on %s %s", request.method, request.url.path, exc_info=exc
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_payload("An internal error occurred."),
        )

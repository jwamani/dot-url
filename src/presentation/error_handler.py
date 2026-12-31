from math import ceil

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from src.domain.exceptions.limit_exceptions import RateLimitExceededError, ServiceUnavailableError
from src.domain.exceptions.link_exceptions import (
    InvalidCursorError,
    LinkExpiredError,
    LinkNotFoundError,
)
from src.domain.exceptions.user_exceptions import EmailAlreadyExistsError, InvalidApiKeyError


def error_response(
    *, status_code: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    """Build an error response in the API's standard envelope."""
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(EmailAlreadyExistsError)
    async def email_conflict_handler(
        _request: Request, exc: EmailAlreadyExistsError
    ) -> JSONResponse:
        return error_response(
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_exists",
            message=str(exc),
        )

    @app.exception_handler(InvalidApiKeyError)
    async def invalid_api_key_handler(_request: Request, _exc: InvalidApiKeyError) -> JSONResponse:
        return error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="invalid_api_key",
            message="A valid API key is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.exception_handler(LinkNotFoundError)
    async def link_not_found_handler(_request: Request, _exc: LinkNotFoundError) -> JSONResponse:
        return error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="link_not_found",
            message="Link not found.",
        )

    @app.exception_handler(InvalidCursorError)
    async def invalid_cursor_handler(_request: Request, _exc: InvalidCursorError) -> JSONResponse:
        return error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_cursor",
            message="The cursor is not valid. Use next_cursor from the previous page.",
        )

    @app.exception_handler(LinkExpiredError)
    async def link_expired_handler(_request: Request, _exc: LinkExpiredError) -> JSONResponse:
        return error_response(
            status_code=status.HTTP_410_GONE,
            code="link_expired",
            message="This link has expired.",
        )

    @app.exception_handler(RateLimitExceededError)
    async def rate_limit_handler(_request: Request, exc: RateLimitExceededError) -> JSONResponse:
        return error_response(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="rate_limit_exceeded",
            message="Too many requests. Please try again later.",
            headers={"Retry-After": str(ceil(exc.retry_after))},
        )

    @app.exception_handler(ServiceUnavailableError)
    async def unavailable_handler(_request: Request, _exc: ServiceUnavailableError) -> JSONResponse:
        return error_response(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="service_unavailable",
            message="The service is busy. Please try again shortly.",
            headers={"Retry-After": "1"},
        )

    @app.exception_handler(Exception)
    async def generic_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
        """Hide the cause from the client; the server log still gets the full traceback."""
        return error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="internal_server_error",
            message="An unexpected error occurred.",
        )

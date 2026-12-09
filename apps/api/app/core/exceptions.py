import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exception: RequestValidationError
    ) -> JSONResponse:
        del request
        details = [
            {"location": list(error.get("loc", ())), "type": error.get("type", "invalid")}
            for error in exception.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "request_validation_error",
                    "message": "Request validation failed.",
                    "details": details,
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exception: StarletteHTTPException
    ) -> JSONResponse:
        del request
        if exception.status_code >= 500:
            message = "An unexpected error occurred."
        else:
            message = exception.detail if isinstance(exception.detail, str) else "Request failed."
        return JSONResponse(
            status_code=exception.status_code,
            headers=exception.headers,
            content={
                "error": {
                    "code": f"http_{exception.status_code}",
                    "message": message,
                }
            },
        )

    @app.exception_handler(OperationalError)
    async def database_unavailable_handler(
        request: Request, exception: OperationalError
    ) -> JSONResponse:
        del request
        logger.warning(
            "Database operation unavailable",
            extra={"dependency": "database", "error_type": type(exception).__name__},
        )
        return JSONResponse(
            status_code=503,
            headers={"Retry-After": "5"},
            content={
                "error": {
                    "code": "database_unavailable",
                    "message": "Database service is unavailable.",
                }
            },
        )

    @app.exception_handler(Exception)
    async def unexpected_exception_handler(request: Request, exception: Exception) -> JSONResponse:
        del request
        logger.error(
            "Unhandled API exception",
            extra={"error_type": type(exception).__name__},
        )
        content: dict[str, Any] = {
            "error": {
                "code": "internal_server_error",
                "message": "An unexpected error occurred.",
            }
        }
        return JSONResponse(status_code=500, content=content)
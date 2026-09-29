from __future__ import annotations

import logging
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from google.api_core import exceptions as gcp_exceptions
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class ErrorBody(BaseModel):
    code: str
    message: str
    field: Optional[str] = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class DomainError(Exception):
    """Base class for errors that map to a fixed (status, code, message)."""


class MissingToken(DomainError): ...


class InvalidToken(DomainError): ...


class ServiceUnavailable(DomainError): ...


class UsernameTaken(DomainError): ...


class UserAlreadyExists(DomainError): ...


class ProfileIncomplete(DomainError): ...


# (HTTP status, code, message, field)
_ERRORS: dict[type[DomainError], tuple[int, str, str, Optional[str]]] = {
    MissingToken: (401, "MISSING_TOKEN", "Authentication is required.", None),
    InvalidToken: (401, "INVALID_TOKEN", "The authentication token is invalid or expired.", None),
    ServiceUnavailable: (503, "SERVICE_UNAVAILABLE", "The service is temporarily unavailable. Please try again.", None),
    UsernameTaken: (409, "USERNAME_TAKEN", "That username is taken. Choose a different username.", "username"),
    UserAlreadyExists: (409, "USER_ALREADY_EXISTS", "This account already has a profile.", None),
    ProfileIncomplete: (403, "PROFILE_INCOMPLETE", "Choose a username to finish setting up your account.", None),
}

# Transient Firestore failures are our fault, not the caller's.
_TRANSIENT = (
    gcp_exceptions.ServiceUnavailable,
    gcp_exceptions.DeadlineExceeded,
    gcp_exceptions.RetryError,
)


def _respond(status: int, code: str, message: str, field: Optional[str] = None) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, field=field))
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(status_code=status, content=body.model_dump(), headers=headers)


def _domain_error_handler(_: Request, exc: Exception) -> JSONResponse:
    status, code, message, field = _ERRORS[type(exc)]  # type: ignore[index]
    return _respond(status, code, message, field)


def _validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    for err in exc.errors():
        if "username" in err["loc"]:
            return _respond(
                422,
                "INVALID_USERNAME",
                "Usernames are 3-20 characters: lowercase letters, numbers, and underscores, starting with a letter or number.",
                "username",
            )
    return _respond(422, "VALIDATION_ERROR", "The request is invalid.")


def _unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, _TRANSIENT):
        logger.warning("Transient backend failure: %r", exc)
        status, code, message, field = _ERRORS[ServiceUnavailable]
        return _respond(status, code, message, field)
    logger.exception("Unhandled error", exc_info=exc)
    return _respond(500, "INTERNAL_ERROR", "Something went wrong. Please try again.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)

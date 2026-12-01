from __future__ import annotations


class AppError(Exception):
    """Base domain error mapped directly to HTTP status codes by the API layer."""

    status_code: int = 400

    def __init__(self, detail: str, *, status_code: int | None = None):
        super().__init__(detail)
        if status_code is not None:
            self.status_code = status_code


class NotFoundError(AppError, LookupError):
    status_code = 404


class ConflictError(AppError, RuntimeError):
    status_code = 409


class DomainValidationError(AppError, ValueError):
    status_code = 400


class UpstreamUnavailableError(AppError, RuntimeError):
    status_code = 502


class FeatureDisabledError(AppError, RuntimeError):
    status_code = 410

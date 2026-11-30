"""Business errors. Services raise them; app/exceptions/handlers.py turns them into HTTP answers."""


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class Conflict(AppError):
    status_code = 409
    code = "conflict"


class NotImplementedYet(AppError):
    status_code = 501
    code = "not_implemented"


class DependencyUnavailable(AppError):
    """Another service is down or the circuit breaker is open: answer fast instead of waiting."""

    status_code = 503
    code = "dependency_unavailable"

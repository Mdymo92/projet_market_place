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


class Forbidden(AppError):
    """Role allowed, but not on this object (a customer reading another customer's order)."""

    status_code = 403
    code = "forbidden"


class InvalidRequest(AppError):
    """Body valid for the schema but not for the business rule (e.g. customer_id missing for staff)."""

    status_code = 422
    code = "invalid_request"

"""Erreurs métier. Les services les lèvent ; app/exceptions/handlers.py les transforme en réponses HTTP."""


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
    """Un autre service est tombé ou le circuit breaker est ouvert : répondre vite au lieu d'attendre."""

    status_code = 503
    code = "dependency_unavailable"


class Forbidden(AppError):
    """Rôle autorisé, mais pas sur cet objet (un client qui lit la commande d'un autre client)."""

    status_code = 403
    code = "forbidden"


class InvalidRequest(AppError):
    """Corps valide pour le schéma mais pas pour la règle métier (par exemple customer_id manquant pour le
    personnel)."""

    status_code = 422
    code = "invalid_request"

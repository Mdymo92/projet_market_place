"""Un seul format d'erreur pour tous les services : {"detail": ..., "code": ..., "request_id": ...}."""

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.exceptions.errors import AppError

_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict"}


def _body(request: Request, detail, code: str) -> dict:
    # X-Request-ID est ajouté par Kong (plugin correlation-id) : il relie l'erreur aux logs et à la trace
    return {"detail": detail, "code": code, "request_id": request.headers.get("x-request-id")}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(_body(request, exc.detail, exc.code), status_code=exc.status_code)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        code = _CODES.get(exc.status_code, "error")
        return JSONResponse(_body(request, exc.detail, code), status_code=exc.status_code, headers=exc.headers)
